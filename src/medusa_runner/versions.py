"""
Which code a run used: package name -> git commit, for the ELN record.

The commit is looked up from where each package was installed, so checkouts can
live anywhere. medusa-server runs in its own environment and passes the versions
of its side in the MEDUSA_SERVER_VERSIONS environment variable.

medusa-server/versions.py is a copy of `package_version` for that environment;
keep the two in sync.
"""

import json
import os
import subprocess
from importlib.metadata import Distribution, distributions
from pathlib import Path
from typing import Dict
from urllib.parse import urlparse
from urllib.request import url2pathname

SERVER_VERSIONS_ENV_VAR = "MEDUSA_SERVER_VERSIONS"


def _git(folder: Path, *args: str) -> str:
    result = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True, timeout=10)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip())
    return result.stdout.strip()


def folder_version(folder: Path) -> str:
    """HEAD commit of the checkout holding folder, with '-dirty' if tracked files were edited."""
    try:
        commit = _git(folder, "rev-parse", "HEAD")
        edited = _git(folder, "status", "--porcelain", "--untracked-files=no")
    except (OSError, RuntimeError, subprocess.SubprocessError) as e:
        return f"ERROR: {e}"
    return f"{commit}-dirty" if edited else commit


def _install_source(dist: Distribution) -> dict:
    """Where pip or uv installed dist from (PEP 610); empty for packages from an index such as PyPI."""
    return json.loads(dist.read_text("direct_url.json") or "{}")


def _source_folder(source: dict) -> Path | None:
    if "dir_info" not in source:
        return None
    return Path(url2pathname(urlparse(source["url"]).path))


def package_version(dist: Distribution) -> str:
    """Commit of an installed package, or its version number if it has no commit."""
    source = _install_source(dist)
    if "vcs_info" in source:
        return source["vcs_info"]["commit_id"]
    folder = _source_folder(source)
    return folder_version(folder) if folder else f"version {dist.version}"


def installed_packages() -> Dict[str, Distribution]:
    """Installed packages by normalised name.

    A checkout's leftover .egg-info can list a package a second time, without
    its install source, so the copy that has one is preferred.
    """
    found: Dict[str, Distribution] = {}
    for dist in distributions():
        name = (dist.metadata["Name"] or "").lower().replace("_", "-")
        if name not in found or _install_source(dist):
            found[name] = dist
    return found


def collect_versions() -> Dict[str, str]:
    """Versions of the runner, medusa-server's side, and every installed driver."""
    try:
        server_versions = json.loads(os.environ.get(SERVER_VERSIONS_ENV_VAR, "{}"))
    except ValueError as e:
        server_versions = {"medusa-server": f"ERROR: {e}"}

    packages = installed_packages()
    runner = packages.get("medusa-runner")
    versions = {"MEDUSA": package_version(runner) if runner else folder_version(Path(__file__).parent)}
    versions.update(server_versions)
    for name, dist in sorted(packages.items()):
        if name.startswith("matterlab-") or name == "medusa-sdl":
            folder = _source_folder(_install_source(dist))
            versions[f"matterlab/{folder.name}" if folder else name] = package_version(dist)
    return versions
