"""Shared fixtures and helpers for the medusa_runner test suite."""

import logging
from pathlib import Path
from typing import Dict, List, Optional

import pytest
import yaml

from medusa_runner.paths import Workdir
from medusa_runner.runner import ExperimentRunner

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
GOLDEN_DIR = Path(__file__).resolve().parent / "golden"


@pytest.fixture
def quiet_logger() -> logging.Logger:
    """A logger that swallows output — keeps test runs clean and writes no log files."""
    logger = logging.getLogger("medusa_runner_test")
    logger.handlers = [logging.NullHandler()]
    logger.propagate = False
    return logger


@pytest.fixture
def repo_root() -> Path:
    return REPO_ROOT


def compile_program(
    yaml_path: Path,
    logger: logging.Logger,
    seed: Optional[int] = None,
    graph_override: Optional[str] = None,
) -> Dict:
    """
    Run a program YAML through the full load -> validate -> compile pipeline and
    return the compiled plan as the dict that would be written to compiled.yaml.

    Non-deterministic fields are normalised so the result can be compared against
    a golden snapshot: `compiled_at` is dropped and `source_file` is reduced to
    its basename.
    """
    runner = ExperimentRunner(
        yaml_path=yaml_path,
        dry_run=True,
        logger=logger,
        random_seed=seed,
        workdir=Workdir(REPO_ROOT),
        graph_override=graph_override,
    )
    runner._compile_all_stages()
    return {
        "metadata": {
            "name": runner.metadata.get("name"),
            "source_file": yaml_path.name,
            "graph_layout": runner.metadata.get("graph_layout"),
            "transfer_order": runner._transfer_order,
            "random_seed": runner._random_seed,
            "total_steps": runner._total_steps,
        },
        "stages": runner._compiled_stages,
    }


def write_program(tmp_path: Path, cfg: Dict, name: str = "program.yaml") -> Path:
    """Dump a config dict to a YAML file under tmp_path and return its path."""
    path = tmp_path / name
    path.write_text(yaml.safe_dump(cfg, sort_keys=False))
    return path


def minimal_cfg(**overrides) -> Dict:
    """A minimal experiment config that passes validation, for targeted mutation."""
    cfg: Dict = {
        "metadata": {"name": "minimal"},
        "experiment": [{"stage": "s1", "at": "0s", "actions": []}],
        "treatments": [
            {
                "name": "t1",
                "vials": ["V1"],
                "stages": [{"stage": "s1", "source": "solvent", "volume": 1.0}],
            }
        ],
    }
    cfg.update(overrides)
    return cfg


def error_matching(errors: List[str], needle: str) -> List[str]:
    """Errors containing `needle` (case-insensitive) — used for readable assertions."""
    return [e for e in errors if needle.lower() in e.lower()]
