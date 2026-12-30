"""
Working-directory layout for the MEDUSA experiment runner.

The runner operates against a *working directory* (not the package install
location) with this layout:

    logs/      run logs
    config/    default_settings/, live_control.yaml, apikey.yaml, optional
               server.yml (medusa-server's settings) and slackbot.py
    graphs/    machine graph JSONs (nodes/links)
    programs/  experiment YAML files

The working directory is resolved from, in order: an explicit --workdir
argument, the MEDUSA_WORKDIR environment variable, the current directory.

Files the runner needs in config/ ship with the package in defaults/ and are
copied into the working directory if missing (Workdir.add_missing_defaults).
"""

import os
import shutil
import sys
from pathlib import Path
from typing import List, Optional

import yaml

WORKDIR_ENV_VAR = "MEDUSA_WORKDIR"

# Dotted module path passed to Medusa(defaults_dir=...); resolved via
# importlib.resources, so the workdir root must be on sys.path (see
# ensure_on_sys_path). Maps to <workdir>/config/default_settings/.
DEFAULT_SETTINGS_MODULE = "config.default_settings"

# Copied to <workdir>/config/ if missing there.
PACKAGED_DEFAULTS = Path(__file__).parent / "defaults"

# Well-known /tmp paths shared with medusa-server's control blueprint.
COMPILED_PLAN_PATH = Path("/tmp/medusa_compiled.yaml")
UPLOAD_PLAN_PATH = Path("/tmp/medusa_compiled_upload.yaml")
CURRENT_GRAPH_PATH = Path("/tmp/current_graph.json")
INTERVENTION_REQUEST_PATH = Path("/tmp/medusa_intervention.json")
INTERVENTION_ACK_PATH = Path("/tmp/medusa_intervention.ack")
LIVE_COMMAND_PATH = Path("/tmp/medusa_live_commands.yaml")
# Present only while the runner is actually inside the await_command poll
# loop (written on entry, removed on exit) — distinguishes "process is
# running" from "process is currently awaiting live commands".
AWAIT_STATE_PATH = Path("/tmp/medusa_await_state.json")
# Held by the runner for the whole of every run; see run_lock.py.
RUN_LOCK_PATH = Path("/tmp/medusa_run.lock")


class Workdir:
    """Resolves the runner's working directory and its standard subpaths."""

    def __init__(self, root: Optional[Path] = None):
        if root is None:
            env = os.environ.get(WORKDIR_ENV_VAR)
            root = Path(env) if env else Path.cwd()
        self.root = Path(root).expanduser().resolve()

    @property
    def logs(self) -> Path:
        return self.root / "logs"

    @property
    def config(self) -> Path:
        return self.root / "config"

    @property
    def graphs(self) -> Path:
        return self.root / "graphs"

    @property
    def programs(self) -> Path:
        return self.root / "programs"

    @property
    def apikey(self) -> Path:
        return self.config / "apikey.yaml"

    def server_setting(self, key: str, default: str) -> str:
        """A value from config/server.yml, which medusa-server and the runner share."""
        try:
            settings = yaml.safe_load((self.config / "server.yml").read_text())
        except FileNotFoundError:
            return default
        return (settings or {}).get(key) or default

    def add_missing_defaults(self) -> List[Path]:
        """Create the standard directories and any missing default file. Returns the files added."""
        for directory in (self.logs, self.config, self.graphs, self.programs):
            directory.mkdir(parents=True, exist_ok=True)
        added = []
        for source in sorted(PACKAGED_DEFAULTS.rglob("*")):
            target = self.config / source.relative_to(PACKAGED_DEFAULTS)
            if source.is_file() and not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
                added.append(target)
        return added

    @property
    def tmp_compiled(self) -> Path:
        return COMPILED_PLAN_PATH

    @property
    def tmp_upload(self) -> Path:
        return UPLOAD_PLAN_PATH

    def graph_path(self, graph_layout: str) -> Path:
        """
        Resolve a metadata `graph_layout` value to a file in graphs/.
        Falls back to the bare filename for legacy values like
        'config/10Valve_6BlueValve.json' written against the old layout.
        """
        candidate = self.graphs / graph_layout
        if not candidate.exists():
            legacy = self.graphs / Path(graph_layout).name
            if legacy.exists():
                return legacy
        return candidate

    def ensure_on_sys_path(self) -> None:
        """
        Make the workdir importable so `config.default_settings` (used by
        Medusa's importlib.resources loading) and the optional
        `config.slackbot` module resolve as namespace packages.
        """
        p = str(self.root)
        if p not in sys.path:
            sys.path.insert(0, p)
