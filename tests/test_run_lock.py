"""One run at a time, in any mode."""

import subprocess
import sys

import pytest

from medusa_runner import runner as runner_module
from medusa_runner.paths import Workdir
from medusa_runner.run_lock import RunLocked, run_lock
from medusa_runner.runner import ExperimentRunner

from conftest import minimal_cfg, write_program


@pytest.fixture
def dry_run(tmp_path, monkeypatch, quiet_logger):
    """A dry run that keeps its shared files under tmp_path."""
    for name in dir(runner_module):
        if name.endswith("_PATH"):
            monkeypatch.setattr(runner_module, name, tmp_path / name)
    return ExperimentRunner(
        write_program(tmp_path, minimal_cfg()), dry_run=True, logger=quiet_logger, workdir=Workdir(tmp_path)
    )


def test_second_run_is_refused_and_touches_nothing(dry_run, tmp_path):
    with run_lock(tmp_path / "RUN_LOCK_PATH"):
        with pytest.raises(SystemExit) as stopped:
            dry_run.run()
    assert stopped.value.code == 1
    assert not (tmp_path / "COMPILED_PLAN_PATH").exists()


def test_lock_is_held_during_the_run_and_released_after(dry_run, tmp_path, monkeypatch):
    held = []

    def stage(*args):
        with pytest.raises(RunLocked), run_lock(tmp_path / "RUN_LOCK_PATH"):
            pass
        held.append(True)

    monkeypatch.setattr(dry_run, "_run_stage", stage)
    dry_run.run()
    assert held
    with run_lock(tmp_path / "RUN_LOCK_PATH"):
        pass


def test_lock_ends_with_a_killed_process(tmp_path):
    path = tmp_path / "lock"
    code = (
        "import sys, time; from pathlib import Path; from medusa_runner.run_lock import run_lock\n"
        "with run_lock(Path(sys.argv[1])): print('held', flush=True); time.sleep(60)"
    )
    process = subprocess.Popen([sys.executable, "-c", code, str(path)], stdout=subprocess.PIPE, text=True)
    assert process.stdout.readline() == "held\n"
    with pytest.raises(RunLocked), run_lock(path):
        pass
    process.kill()
    process.wait()
    with run_lock(path):
        pass
