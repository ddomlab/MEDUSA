"""Shared helpers: duration/step-range parsing, logging, Slack alerts."""

import importlib
import logging
import re
import sys
from pathlib import Path
from typing import Any


def parse_step_ranges(ranges: list[str], total: int = 0) -> set:
    """
    Parse step range strings into a set of 1-indexed step numbers.
    Accepts individual steps ("3"), closed ranges ("1:5" or "1-5"), and
    open-ended ranges ("3:" = from 3 to end, ":5" = from 1 to 5). '-' and
    ':' are interchangeable as range separators. Requires `total` to
    resolve open ends; pass 0 to defer validation until total is known.
    """
    steps: set = set()
    for r in ranges:
        r = r.replace("-", ":", 1)
        if ":" in r:
            parts = r.split(":", 1)
            start = int(parts[0]) if parts[0] else 1
            end = int(parts[1]) if parts[1] else total
            if end == 0:
                raise ValueError(f"Range '{r}' has an open end but total step count is not yet known.")
            if start > end:
                raise ValueError(f"Invalid step range '{r}': start must be <= end.")
            steps.update(range(start, end + 1))
        else:
            steps.add(int(r))
    return steps


def parse_duration(s: str) -> float:
    """
    Parse a duration string into seconds.
    Supports formats: '1h', '30m', '45s', '1h30m', '1h30m45s', '2h15s', etc.
    Args:
        s: Duration string.
    Returns:
        Duration in seconds as a float.
    Raises:
        ValueError: If the string cannot be parsed.
    """
    s = str(s).strip()
    pattern = r"^(?:(\d+(?:\.\d+)?)h)?(?:(\d+(?:\.\d+)?)m)?(?:(\d+(?:\.\d+)?)s)?$"
    m = re.match(pattern, s)
    if not m or not any(m.groups()):
        raise ValueError(f"Cannot parse duration: '{s}'. Expected format like '1h', '30m', '1h30m45s'.")
    hours = float(m.group(1) or 0)
    minutes = float(m.group(2) or 0)
    seconds = float(m.group(3) or 0)
    return hours * 3600 + minutes * 60 + seconds


def seconds_to_duration_str(seconds: float) -> str:
    """Convert seconds back to a human-readable duration string."""
    seconds = int(seconds)
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    parts = []
    if h:
        parts.append(f"{h}h")
    if m:
        parts.append(f"{m}m")
    if s or not parts:
        parts.append(f"{s}s")
    return "".join(parts)


def setup_logger(log_file: str | None, log_dir: Path, name: str = "MedusaYAML") -> logging.Logger:
    """
    Configure and return the experiment logger.
    Args:
        log_file: Log file name inside log_dir, or None for stdout only.
        log_dir: Directory to hold log files (created if missing).
    Returns:
        Configured Logger instance.
    """
    logger = logging.getLogger(name)
    logger.setLevel(logging.DEBUG)
    logger.propagate = False

    for h in list(logger.handlers):
        logger.removeHandler(h)
        h.close()

    fmt = "[%(asctime)s] %(levelname)s — %(message)s"
    datefmt = "%Y-%m-%d %H:%M:%S"
    formatter = logging.Formatter(fmt, datefmt=datefmt)
    ch = logging.StreamHandler(sys.stdout)
    ch.setFormatter(formatter)
    logger.addHandler(ch)
    if log_file:
        log_dir.mkdir(parents=True, exist_ok=True)
        fh = logging.FileHandler(log_dir / log_file)
        fh.setFormatter(formatter)
        logger.addHandler(fh)
    return logger


# Slack integration is optional: config/slackbot.py in the working directory,
# imported lazily so the workdir can be put on sys.path first.
_slackbot: Any = None
_slack_import_attempted = False


def _get_slackbot() -> Any | None:
    global _slackbot, _slack_import_attempted
    if not _slack_import_attempted:
        _slack_import_attempted = True
        try:
            _slackbot = importlib.import_module("config.slackbot")
        except ImportError:
            _slackbot = None
    return _slackbot


def slack_alert(message: str, logger: logging.Logger) -> None:
    """
    Send a Slack message if the integration is available, otherwise log a warning.
    Args:
        message: Message text.
        logger: Logger instance.
    """
    slackbot = _get_slackbot()
    if slackbot is not None:
        try:
            slackbot.send_message(message)
        except Exception as e:
            logger.warning(f"Slack alert failed: {e}")
    else:
        logger.warning(f"Slack not available. Would have sent: {message}")
