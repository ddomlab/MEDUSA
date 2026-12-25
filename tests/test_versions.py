"""Git commits recorded with an ELN upload."""

import json
import subprocess

import pytest

from medusa_runner import versions


class FakeDist:
    version = "1.2.3"

    def __init__(self, name, source=None):
        self.metadata = {"Name": name}
        self.source = source

    def read_text(self, filename):
        return json.dumps(self.source) if self.source else None


@pytest.fixture
def checkout(tmp_path):
    folder = tmp_path / "my pumps"
    folder.mkdir()
    (folder / "a.py").write_text("1")
    git = ["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-qm", "x"], check=True)
    return folder


def head(folder):
    return subprocess.check_output(["git", "-C", str(folder), "rev-parse", "HEAD"], text=True).strip()


def test_checkout_edits_are_marked(checkout):
    assert versions.folder_version(checkout) == head(checkout)
    (checkout / "untracked.txt").write_text("")
    assert versions.folder_version(checkout) == head(checkout)
    (checkout / "a.py").write_text("2")
    assert versions.folder_version(checkout) == f"{head(checkout)}-dirty"


def test_folder_without_git_is_an_error_not_a_crash(tmp_path):
    assert versions.folder_version(tmp_path).startswith("ERROR")


def test_collect(checkout, monkeypatch):
    monkeypatch.setattr(
        versions,
        "distributions",
        lambda: [
            FakeDist("medusa-runner", {"url": "https://x", "vcs_info": {"commit_id": "abc"}}),
            FakeDist("medusa_runner"),  # leftover .egg-info
            FakeDist("matterlab_pumps", {"url": checkout.as_uri(), "dir_info": {"editable": True}}),
            FakeDist("medusa-sdl"),
            FakeDist("unrelated"),
        ],
    )
    monkeypatch.setenv(versions.SERVER_VERSIONS_ENV_VAR, '{"medusa-server": "def"}')
    assert versions.collect_versions() == {
        "MEDUSA": "abc",
        "medusa-server": "def",
        "matterlab/my pumps": head(checkout),
        "medusa-sdl": "version 1.2.3",
    }
