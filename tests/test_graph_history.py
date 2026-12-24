"""Last-used-graph memory: hashing, comparison, and the recorded file format."""

import json

import pytest

from medusa_runner import graph_history as gh

GRAPH = {"nodes": [{"name": "V1", "type": "Vessel"}], "links": []}


@pytest.fixture
def workdir(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "graphs").mkdir()
    return tmp_path


def write_graph(workdir, name, obj):
    path = workdir / "graphs" / name
    path.write_text(json.dumps(obj))
    return path


def test_first_use_is_new_and_recording_makes_it_ok(workdir):
    graph = write_graph(workdir, "A.json", GRAPH)
    config = workdir / "config"

    assert gh.check(config, "p.yaml", "A.json", graph)["status"] == "new"
    gh.record(config, "p.yaml", "A.json", graph)
    assert gh.check(config, "p.yaml", "A.json", graph)["status"] == "ok"


def test_cosmetic_resave_is_not_a_change(workdir):
    graph = write_graph(workdir, "A.json", GRAPH)
    config = workdir / "config"
    gh.record(config, "p.yaml", "A.json", graph)

    # Same topology, different key order and indentation — as the graph editor
    # may write it back out.
    graph.write_text(json.dumps({"links": [], "nodes": GRAPH["nodes"]}, indent=4))
    assert gh.check(config, "p.yaml", "A.json", graph)["status"] == "ok"


def test_edited_graph_is_changed_content(workdir):
    graph = write_graph(workdir, "A.json", GRAPH)
    config = workdir / "config"
    gh.record(config, "p.yaml", "A.json", graph)

    write_graph(workdir, "A.json", {"nodes": [], "links": []})
    result = gh.check(config, "p.yaml", "A.json", graph)
    assert result["status"] == "changed_content"
    assert result["changed"] is True


def test_different_graph_file_is_changed_file(workdir):
    a = write_graph(workdir, "A.json", GRAPH)
    b = write_graph(workdir, "B.json", {"nodes": [], "links": []})
    config = workdir / "config"
    gh.record(config, "p.yaml", "A.json", a)

    result = gh.check(config, "p.yaml", "B.json", b)
    assert result["status"] == "changed_file"
    assert result["previous"]["graph_layout"] == "A.json"


def test_history_is_per_device_not_per_program(workdir):
    a = write_graph(workdir, "A.json", GRAPH)
    b = write_graph(workdir, "B.json", {"nodes": [], "links": []})
    config = workdir / "config"
    gh.record(config, "p.yaml", "A.json", a)

    # A different program on a different graph is still a change for the device.
    result = gh.check(config, "other.yaml", "B.json", b)
    assert result["status"] == "changed_file"
    assert result["previous"]["program"] == "p.yaml"
    # ...and a different program on the same graph is fine.
    assert gh.check(config, "other.yaml", "A.json", a)["status"] == "ok"


def test_latest_run_wins(workdir):
    a = write_graph(workdir, "A.json", GRAPH)
    b = write_graph(workdir, "B.json", {"nodes": [], "links": []})
    config = workdir / "config"
    gh.record(config, "p.yaml", "A.json", a)
    gh.record(config, "q.yaml", "B.json", b)

    # p.yaml last used A, but the device has since run B.
    assert gh.check(config, "p.yaml", "A.json", a)["status"] == "changed_file"
    assert gh.check(config, "p.yaml", "B.json", b)["status"] == "ok"
    assert [r["program"] for r in gh.load_history(config)["runs"]] == ["p.yaml", "q.yaml"]


def test_runs_log_is_capped(workdir, monkeypatch):
    a = write_graph(workdir, "A.json", GRAPH)
    config = workdir / "config"
    monkeypatch.setattr(gh, "MAX_RUNS", 3)
    for i in range(5):
        gh.record(config, f"p{i}.yaml", "A.json", a)

    runs = gh.load_history(config)["runs"]
    assert [r["program"] for r in runs] == ["p2.yaml", "p3.yaml", "p4.yaml"]


def test_version1_file_uses_most_recent_entry(workdir):
    a = write_graph(workdir, "A.json", GRAPH)
    config = workdir / "config"
    v1 = {
        "version": 1,
        "programs": {
            "old.yaml": {
                "graph_layout": "Z.json",
                "graph_hash": "sha256:00",
                "last_used": "2026-11-01T00:00:00+00:00",
            },
            "new.yaml": {
                "graph_layout": "A.json",
                "graph_hash": gh.graph_hash(a),
                "last_used": "2026-11-17T00:00:00+00:00",
            },
        },
    }
    gh.history_path(config).write_text(json.dumps(v1))

    assert gh.load_history(config)["last"]["program"] == "new.yaml"
    assert gh.check(config, "anything.yaml", "A.json", a)["status"] == "ok"
    gh.record(config, "anything.yaml", "A.json", a)
    data = json.loads(gh.history_path(config).read_text())
    assert data["version"] == gh.HISTORY_VERSION
    assert "programs" not in data
    assert len(data["runs"]) == 3


def test_missing_and_absent_graph_never_report_changed(workdir):
    config = workdir / "config"
    missing = workdir / "graphs" / "nope.json"

    assert gh.check(config, "p.yaml", "nope.json", missing)["status"] == "missing"
    assert gh.check(config, "p.yaml", None, None)["status"] == "no_graph"
    assert gh.check(config, "p.yaml", None, None)["changed"] is False


def test_recorded_file_matches_the_documented_format(workdir):
    graph = write_graph(workdir, "A.json", GRAPH)
    config = workdir / "config"
    gh.record(config, "p.yaml", "A.json", graph)

    data = json.loads(gh.history_path(config).read_text())
    assert data["version"] == gh.HISTORY_VERSION
    entry = data["last"]
    assert entry["program"] == "p.yaml"
    assert data["runs"] == [entry]
    assert entry["graph_layout"] == "A.json"
    assert entry["graph_hash"].startswith("sha256:")
    assert entry["mode"] == "live"
    assert entry["last_used"]


def test_corrupt_history_reads_as_empty(workdir):
    config = workdir / "config"
    gh.history_path(config).write_text("{not json")
    graph = write_graph(workdir, "A.json", GRAPH)

    assert gh.load_history(config) == {"last": None, "runs": []}
    assert gh.check(config, "p.yaml", "A.json", graph)["status"] == "new"
