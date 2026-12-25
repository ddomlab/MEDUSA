"""Working-directory defaults and shared settings."""

import json
import sys

import pytest

from medusa_runner import cli
from medusa_runner.eln import ELN_EXPERIMENTS_URL, ELNReporter
from medusa_runner.paths import Workdir


def test_missing_defaults_are_added_and_edits_kept(tmp_path):
    workdir = Workdir(tmp_path)
    added = {str(p.relative_to(workdir.config)) for p in workdir.add_missing_defaults()}
    assert {"live_control.yaml", "default_settings/GraphDefaults.json"} <= added

    edited = workdir.config / "default_settings" / "GraphDefaults.json"
    edited.write_text("{}")
    (workdir.config / "live_control.yaml").unlink()
    assert workdir.add_missing_defaults() == [workdir.config / "live_control.yaml"]
    assert json.loads(edited.read_text()) == {}


def test_init_command(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["medusa-run", "--init", "--workdir", str(tmp_path / "data")])
    cli.main()
    assert (tmp_path / "data" / "programs").is_dir()
    assert "Working directory ready" in capsys.readouterr().out


def test_program_is_required_without_init(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["medusa-run"])
    with pytest.raises(SystemExit):
        cli.main()


def test_eln_address_from_server_settings(tmp_path, quiet_logger):
    workdir = Workdir(tmp_path)
    assert ELNReporter(7, workdir, quiet_logger).experiment_url == f"{ELN_EXPERIMENTS_URL}/7"
    workdir.config.mkdir()
    (workdir.config / "server.yml").write_text("eln_url: http://eln.test/experiments/\n")
    assert ELNReporter(7, workdir, quiet_logger).experiment_url == "http://eln.test/experiments/7"
