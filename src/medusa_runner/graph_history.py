"""
Per-program memory of which machine graph was last used.

A protocol (experiment YAML) is written against a particular machine graph.
Running it against a *different* graph — or against the same filename after
the graph editor changed its contents — is usually a mistake, so each live
run records the graph it used and later runs compare against that record.

The record lives in a JSON file in the runner's ``config/`` directory
(``<workdir>/config/graph_history.json``). It is a shared *file contract*,
not shared Python state: medusa-server reads and writes the same format from
its own venv (see ``medusa-server/control_blueprint.py``) so the web UI can
warn before launching. Keep the two implementations in sync.

Format::

    {
      "version": 1,
      "programs": {
        "<program yaml filename>": {
          "graph_layout": "10Valve_6BlueValve.json",
          "graph_hash": "sha256:<64 hex>",
          "last_used": "2026-11-17T09:12:33+00:00",
          "mode": "live"
        }
      }
    }

Statuses returned by :func:`check`:

``ok``              same file, same contents as last time
``new``             no record for this program yet
``changed_file``    a different graph_layout than last time
``changed_content`` same filename, but the file's contents changed
``missing``         the graph file does not exist on disk
``no_graph``        the program declares no graph_layout
"""

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

HISTORY_FILENAME = "graph_history.json"
HISTORY_VERSION = 1


def history_path(config_dir: Path) -> Path:
    """Location of the history file inside a runner config/ directory."""
    return Path(config_dir) / HISTORY_FILENAME


def graph_hash(graph_path: Path | None) -> str | None:
    """
    Content hash of a machine graph file, as ``sha256:<hex>``.

    Graph JSON is hashed in a canonical form (sorted keys, no whitespace) so
    that a re-save by the graph editor only changes the hash when the actual
    topology changed. Files that are not valid JSON fall back to a hash of
    the raw bytes. Returns None if the file is missing or unreadable.
    """
    if graph_path is None:
        return None
    try:
        raw = Path(graph_path).read_bytes()
    except OSError:
        return None
    try:
        canonical = json.dumps(json.loads(raw.decode("utf-8")), sort_keys=True, separators=(",", ":")).encode(
            "utf-8"
        )
    except (ValueError, UnicodeDecodeError):
        canonical = raw
    return "sha256:" + hashlib.sha256(canonical).hexdigest()


def load_history(config_dir: Path) -> dict[str, dict]:
    """Read the program→graph record map. Missing or corrupt files read as empty."""
    try:
        data = json.loads(history_path(config_dir).read_text())
    except (OSError, ValueError):
        return {}
    programs = data.get("programs")
    return programs if isinstance(programs, dict) else {}


def check(
    config_dir: Path,
    program: str,
    graph_layout: str | None,
    graph_path: Path | None,
) -> dict:
    """
    Compare the graph a program is about to use against the last recorded one.

    Returns a dict with ``status`` (see module docstring), the current
    ``graph_layout``/``graph_hash``, and ``previous`` (the stored record, or
    None). ``changed`` is True for the two statuses worth warning about.
    """
    current_hash = graph_hash(graph_path)
    previous = load_history(config_dir).get(program)

    if not graph_layout:
        status = "no_graph"
    elif current_hash is None:
        status = "missing"
    elif previous is None:
        status = "new"
    elif previous.get("graph_layout") != graph_layout:
        status = "changed_file"
    elif previous.get("graph_hash") != current_hash:
        status = "changed_content"
    else:
        status = "ok"

    return {
        "status": status,
        "changed": status in ("changed_file", "changed_content"),
        "program": program,
        "graph_layout": graph_layout,
        "graph_hash": current_hash,
        "graph_path": str(graph_path) if graph_path else None,
        "previous": previous,
    }


def record(
    config_dir: Path,
    program: str,
    graph_layout: str | None,
    graph_path: Path | None,
    mode: str = "live",
) -> dict | None:
    """
    Remember the graph a program just ran with. No-op (returns None) if the
    program declares no graph or the file could not be hashed.

    The whole file is rewritten; it is small and written at most once per run.
    """
    current_hash = graph_hash(graph_path)
    if not graph_layout or current_hash is None:
        return None

    entry = {
        "graph_layout": graph_layout,
        "graph_hash": current_hash,
        "last_used": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "mode": mode,
    }
    programs = load_history(config_dir)
    programs[program] = entry

    path = history_path(config_dir)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps({"version": HISTORY_VERSION, "programs": programs}, indent=2) + "\n")
        tmp.replace(path)
    except OSError:
        return None
    return entry


def describe(result: dict) -> str:
    """One-line human-readable summary of a :func:`check` result."""
    short = (result.get("graph_hash") or "")[7:15]
    prev = result.get("previous") or {}
    prev_short = (prev.get("graph_hash") or "")[7:15]
    status = result["status"]
    if status == "changed_file":
        return (
            f"{result['program']} last ran with graph "
            f"'{prev.get('graph_layout')}' ({prev_short}, {prev.get('last_used')}) "
            f"but is now set to '{result['graph_layout']}' ({short})."
        )
    if status == "changed_content":
        return (
            f"Graph '{result['graph_layout']}' has been edited since "
            f"{result['program']} last ran with it "
            f"({prev_short} on {prev.get('last_used')} → {short})."
        )
    if status == "new":
        return (
            f"No previous graph recorded for {result['program']} (now '{result['graph_layout']}', {short})."
        )
    if status == "missing":
        return f"Graph file not found for {result['program']}: {result.get('graph_path')}"
    if status == "no_graph":
        return f"{result['program']} declares no graph_layout."
    return f"{result['program']} is using its usual graph '{result['graph_layout']}' ({short})."
