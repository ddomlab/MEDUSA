"""
Device-level memory of which machine graph was last used.

The machine has one physical configuration at a time. Every live run records
the graph it used, and the next run — of *any* program — is compared against
that record. Running against a different graph file, or against the same file
after the graph editor changed its contents, raises a warning so a mismatched
protocol/graph pairing is caught before hardware moves.

The record lives in a JSON file in the runner's ``config/`` directory
(``<workdir>/config/graph_history.json``). It is a shared *file contract*,
not shared Python state: medusa-server reads the same format from its own
venv (``medusa-server/graph_history.py``) so the web UI can warn before
launching. Keep the two implementations in sync.

Format::

    {
      "version": 2,
      "last": {
        "program": "<program yaml filename>",
        "graph_layout": "10Valve_6BlueValve.json",
        "graph_hash": "sha256:<64 hex>",
        "last_used": "2026-11-17T09:12:33+00:00",
        "mode": "live"
      },
      "runs": [ <same shape as "last">, ... ]   # oldest first, capped
    }

Version 1 files (``{"programs": {name: record}}``, per-program) are read by
taking the most recently used record as ``last``.

Statuses returned by :func:`check`:

``ok``              same graph file and contents as the last live run
``new``             no live run recorded on this device yet
``changed_file``    a different graph_layout than the last live run
``changed_content`` same filename, but the file's contents changed
``missing``         the graph file does not exist on disk
``no_graph``        the program declares no graph_layout
"""

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

HISTORY_FILENAME = "graph_history.json"
HISTORY_VERSION = 2
MAX_RUNS = 200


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


def load_history(config_dir: Path) -> dict:
    """
    Read the history as ``{"last": record | None, "runs": [record, ...]}``.

    Missing or corrupt files read as empty. Version 1 (per-program) files are
    converted: their records become ``runs`` and the newest one is ``last``.
    """
    try:
        data = json.loads(history_path(config_dir).read_text())
    except (OSError, ValueError):
        data = None
    if not isinstance(data, dict):
        return {"last": None, "runs": []}

    if isinstance(data.get("programs"), dict) and "last" not in data:
        runs = [{"program": name, **rec} for name, rec in data["programs"].items() if isinstance(rec, dict)]
        runs.sort(key=lambda r: r.get("last_used") or "")
        return {"last": runs[-1] if runs else None, "runs": runs}

    last = data.get("last")
    runs = data.get("runs")
    return {
        "last": last if isinstance(last, dict) else None,
        "runs": runs if isinstance(runs, list) else [],
    }


def check(
    config_dir: Path,
    program: str,
    graph_layout: str | None,
    graph_path: Path | None,
) -> dict:
    """
    Compare the graph a program is about to use against the device's last
    live run (of any program).

    Returns a dict with ``status`` (see module docstring), the current
    ``graph_layout``/``graph_hash``, and ``previous`` (the device's last
    record, including which ``program`` ran, or None). ``changed`` is True for
    the two statuses worth warning about.
    """
    current_hash = graph_hash(graph_path)
    previous = load_history(config_dir)["last"]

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
    Remember the graph the device just ran with. No-op (returns None) if the
    program declares no graph or the file could not be hashed.

    The whole file is rewritten; it is small and written at most once per run.
    """
    current_hash = graph_hash(graph_path)
    if not graph_layout or current_hash is None:
        return None

    entry = {
        "program": program,
        "graph_layout": graph_layout,
        "graph_hash": current_hash,
        "last_used": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "mode": mode,
    }
    runs = load_history(config_dir)["runs"]
    runs.append(entry)
    runs = runs[-MAX_RUNS:]

    path = history_path(config_dir)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps({"version": HISTORY_VERSION, "last": entry, "runs": runs}, indent=2) + "\n")
        tmp.replace(path)
    except OSError:
        return None
    return entry


def describe(result: dict) -> str:
    """One-line human-readable summary of a :func:`check` result."""
    short = (result.get("graph_hash") or "")[7:15]
    prev = result.get("previous") or {}
    prev_short = (prev.get("graph_hash") or "")[7:15]
    prev_run = f"{prev.get('program')}, {prev.get('last_used')}"
    status = result["status"]
    if status == "changed_file":
        return (
            f"The last live run on this device ({prev_run}) used graph "
            f"'{prev.get('graph_layout')}' ({prev_short}), but {result['program']} "
            f"is set to '{result['graph_layout']}' ({short})."
        )
    if status == "changed_content":
        return (
            f"Graph '{result['graph_layout']}' has been edited since the last live "
            f"run on this device ({prev_run}): {prev_short} → {short}."
        )
    if status == "new":
        return f"No previous live run recorded on this device (now '{result['graph_layout']}', {short})."
    if status == "missing":
        return f"Graph file not found for {result['program']}: {result.get('graph_path')}"
    if status == "no_graph":
        return f"{result['program']} declares no graph_layout."
    return (
        f"Same graph as the last live run on this device ('{result['graph_layout']}', {short}; {prev_run})."
    )
