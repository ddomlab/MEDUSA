"""
ELN (elabFTW) integration: file uploads, repo version capture, and
pressure/temperature/humidity (pth) reporting for an experiment record.
"""

import json
import logging
import os
import statistics
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional
from urllib.parse import urlencode

import requests
import yaml

from .paths import Workdir

ELN_EXPERIMENTS_URL = "https://eln.ddomlab.org/api/v2/experiments"
PTH_RANGE_URL = "https://eln.ddomlab.org:5000/pth/api/range"
PTH_DASHBOARD_URL = "https://eln.ddomlab.org:5000/pth/dashboard"


class ELNReporter:
    """
    Uploads experiment artifacts and environment metadata to an ELN experiment.
    Args:
        eln_exp_id: ELN experiment ID to upload to.
        workdir: Working directory (used to locate config/apikey.yaml).
        logger: Logger instance.
    """

    def __init__(self, eln_exp_id: int, workdir: Workdir, logger: logging.Logger):
        self.eln_exp_id = eln_exp_id
        self.workdir = workdir
        self.logger = logger

    def _load_eln_api_key(self) -> Optional[str]:
        """Load the ELN API key from config/apikey.yaml, falling back to the ELN_API_KEY env var."""
        apikey_path = self.workdir.apikey
        if apikey_path.exists():
            try:
                key = yaml.safe_load(apikey_path.read_text()).get("ELN_API_KEY")
                if key:
                    return key
            except Exception as e:
                self.logger.warning(f"Could not read {apikey_path}: {e}")
        return os.getenv("ELN_API_KEY") or None

    def _eln_upload_file(
        self, local_path: Path, upload_name: str, headers: Dict, mime_type: str = "text/plain"
    ) -> None:
        """POST a single file to the ELN uploads endpoint, named upload_name."""
        url = f"{ELN_EXPERIMENTS_URL}/{self.eln_exp_id}/uploads"
        try:
            with open(local_path, "rb") as f:
                resp = requests.post(
                    url,
                    headers=headers,
                    files={"file": (upload_name, f, mime_type)},
                )
            resp.raise_for_status()
            self.logger.info(f"ELN upload '{upload_name}' successful (HTTP {resp.status_code}).")
        except Exception as e:
            self.logger.error(f"ELN upload '{upload_name}' failed: {e}")

    def _collect_repo_versions(self) -> str:
        """Return a YAML string mapping repo name -> HEAD commit SHA for all known repos."""
        fixed_repos = { # TODO: make this configurable / fetch from package metadata or something.
            "MEDUSA": "/home/medusa/MEDUSA",
            "medusa-server": "/home/medusa/medusa-server",
            "medusa-apps": "/home/medusa/medusa-apps",
        }
        matterlab_root = Path("/home/medusa/matterlab")
        matterlab_repos = {}
        if matterlab_root.is_dir():
            for child in sorted(matterlab_root.iterdir()):
                if child.is_dir() and (child / ".git").exists():
                    matterlab_repos[f"matterlab/{child.name}"] = str(child)

        versions: Dict[str, str] = {}
        for name, path in {**fixed_repos, **matterlab_repos}.items():
            try:
                result = subprocess.run(
                    ["/usr/bin/git", "-C", path, "rev-parse", "HEAD"],
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                versions[name] = (
                    result.stdout.strip() if result.returncode == 0 else f"ERROR: {result.stderr.strip()}"
                )
            except Exception as e:
                versions[name] = f"ERROR: {e}"

        return yaml.dump(versions, default_flow_style=False, sort_keys=False, allow_unicode=True)

    def upload_start(self, yaml_path: Path, graph_path: Optional[Path]) -> None:
        """Upload instructions.yaml, versions.yaml, and the machine graph at experiment start."""
        key = self._load_eln_api_key()
        if not key:
            self.logger.warning("ELN API key not found. Skipping start uploads.")
            return
        headers = {"Authorization": f"{key}"}
        self.logger.info(f"ELN start upload to experiment {self.eln_exp_id}...")
        self._eln_upload_file(yaml_path, "instructions.yaml", headers)
        versions_path = Path("/tmp/medusa_versions.yaml")
        try:
            versions_path.write_text(self._collect_repo_versions())
            self._eln_upload_file(versions_path, "versions.yaml", headers)
        finally:
            versions_path.unlink(missing_ok=True)

        if graph_path is None:
            self.logger.warning("No 'graph_layout' in metadata. Skipping graph upload.")
        elif not graph_path.exists():
            self.logger.warning(f"Graph layout file not found: {graph_path}. Skipping graph upload.")
        else:
            self._eln_upload_file(graph_path, "graph.json", headers, mime_type="application/json")

    def upload_end(self, compiled_path: Path, start: datetime, end: datetime) -> None:
        """Upload compiled.yaml after all stages complete, then post pth metadata."""
        key = self._load_eln_api_key()
        if not key:
            self.logger.warning("ELN API key not found. Skipping compiled upload.")
            return
        headers = {"Authorization": f"{key}"}
        self.logger.info(f"ELN end upload to experiment {self.eln_exp_id}...")
        self._eln_upload_file(compiled_path, "compiled.yaml", headers)
        self._log_pth(start=start, end=end)

    # ------------------------------------------------------------------
    # pth (pressure/temperature/humidity) reporting
    # ------------------------------------------------------------------
    def _get_pth(self, start: datetime, end: datetime) -> dict:
        """Fetch pressure/temperature/humidity readings with time in [start, end], inclusive."""
        response = requests.get(
            url=PTH_RANGE_URL,
            params={"start": start.isoformat(), "end": end.isoformat()},
        )
        response.raise_for_status()
        return response.json()

    def _pth_stats(self, readings: List[dict]) -> Dict[str, Dict[str, Optional[float]]]:
        """Compute mean and standard deviation for the pressure/temperature/humidity channels across a list of pth readings."""
        samples: Dict[str, List[float]] = {"pressure": [], "temperature": [], "humidity": []}
        for reading in readings:
            for key, value in reading.items():
                if not isinstance(value, (int, float)):
                    continue
                key_lower = key.lower()
                for category in samples:
                    if category in key_lower:
                        samples[category].append(value)
                        break
        stats: Dict[str, Dict[str, Optional[float]]] = {}
        for category, values in samples.items():
            stats[category] = {
                "mean": sum(values) / len(values) if values else None,
                "stdev": statistics.stdev(values) if len(values) >= 2 else None,
            }
        return stats

    def _eln_patch_extra_fields(self, extra_fields: Dict[str, Dict], headers: Dict) -> None:
        """Merge the given fields into the experiment's metadata.extra_fields via the ELN API."""
        url = f"{ELN_EXPERIMENTS_URL}/{self.eln_exp_id}"
        try:
            resp = requests.get(url, headers=headers)
            resp.raise_for_status()
            raw_metadata = resp.json().get("metadata")
            metadata = json.loads(raw_metadata) if raw_metadata else {}
            metadata.setdefault("extra_fields", {}).update(extra_fields)
            resp = requests.patch(url, headers=headers, json={"metadata": json.dumps(metadata)})
            resp.raise_for_status()
            self.logger.info("ELN pth metadata update successful.")
        except Exception as e:
            self.logger.error(f"ELN pth metadata update failed: {e}")

    def _log_pth(self, start: datetime, end: datetime) -> None:
        """Fetch pth readings for the experiment window, upload the raw data, and post stats/links as ELN extra_fields."""
        key = self._load_eln_api_key()
        if not key:
            self.logger.warning("ELN API key not found. Skipping pth metadata update.")
            return
        try:
            readings = self._get_pth(start=start, end=end)
        except Exception as e:
            self.logger.error(f"Failed to fetch pth readings: {e}")
            return

        headers = {"Authorization": f"{key}"}
        pth_path = Path("/tmp/medusa_pth.json")
        try:
            pth_path.write_text(json.dumps(readings, indent=2))
            self._eln_upload_file(pth_path, "pth.json", headers, mime_type="application/json")
        finally:
            pth_path.unlink(missing_ok=True)

        stats = self._pth_stats(readings)

        def fmt(value: Optional[float]) -> str:
            return "" if value is None else f"{value:.2f}"

        query = urlencode({"start": start.isoformat(), "end": end.isoformat()})
        extra_fields = {
            "Start Time": {
                "type": "datetime-local",
                "value": start.strftime("%Y-%m-%dT%H:%M"),
                "position": 1,
            },
            "End Time": {"type": "datetime-local", "value": end.strftime("%Y-%m-%dT%H:%M"), "position": 2},
            "Average Pressure": {
                "type": "number",
                "unit": "Pa",
                "units": ["Pa"],
                "value": fmt(stats["pressure"]["mean"]),
                "position": 3,
            },
            "Pressure Std Dev": {
                "type": "number",
                "unit": "Pa",
                "units": ["Pa"],
                "value": fmt(stats["pressure"]["stdev"]),
                "position": 4,
            },
            "Average Temperature": {
                "type": "number",
                "unit": "°C",
                "units": ["°C"],
                "value": fmt(stats["temperature"]["mean"]),
                "position": 5,
            },
            "Temperature Std Dev": {
                "type": "number",
                "unit": "°C",
                "units": ["°C"],
                "value": fmt(stats["temperature"]["stdev"]),
                "position": 6,
            },
            "Average Humidity": {
                "type": "number",
                "unit": "%",
                "units": ["%"],
                "value": fmt(stats["humidity"]["mean"]),
                "position": 7,
            },
            "Humidity Std Dev": {
                "type": "number",
                "unit": "%",
                "units": ["%"],
                "value": fmt(stats["humidity"]["stdev"]),
                "position": 8,
            },
            "PTH Dashboard View": {"type": "url", "value": f"{PTH_DASHBOARD_URL}?{query}", "position": 9},
        }
        self._eln_patch_extra_fields(extra_fields, headers)
