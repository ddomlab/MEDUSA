"""
Tests for medusa_runner.compiler.

The centrepiece is a golden-file test: programs/DV_test.yaml compiled with
--seed 42 must match tests/golden/DV_test_seed42.yaml byte-for-byte (modulo the
compile timestamp). That single assertion covers transfer ordering, the
global -> treatment -> stage parameter inheritance chain, and per-action
compilation in one go.

Regenerate the snapshot after an intentional change with:

    uv run python tests/regenerate_golden.py
"""
import random

import pytest
import yaml

from medusa_runner.compiler import ExperimentCompiler, action_description
from medusa_runner.models import TRANSFER_DEFAULTS, ExperimentStage, Treatment

from conftest import GOLDEN_DIR, PROGRAMS_DIR, compile_program

GOLDEN_PATH = GOLDEN_DIR / "DV_test_seed42.yaml"


# ---------------------------------------------------------------------------
# Golden-file test
# ---------------------------------------------------------------------------
def test_dv_test_compiles_to_golden_snapshot(quiet_logger):
    """
    Any change to transfer order, parameter inheritance, or action compilation
    shows up here as a diff. If the change is intended, regenerate the snapshot.
    """
    compiled = compile_program(PROGRAMS_DIR / "DV_test.yaml", quiet_logger, seed=42)
    expected = yaml.safe_load(GOLDEN_PATH.read_text())
    assert compiled == expected


def test_golden_compilation_is_deterministic(quiet_logger):
    """Seeded 'random' transfer order must be reproducible across runs."""
    first = compile_program(PROGRAMS_DIR / "DV_test.yaml", quiet_logger, seed=42)
    second = compile_program(PROGRAMS_DIR / "DV_test.yaml", quiet_logger, seed=42)
    assert first == second


def test_different_seeds_produce_different_orderings(quiet_logger):
    a = compile_program(PROGRAMS_DIR / "DV_test.yaml", quiet_logger, seed=42)
    b = compile_program(PROGRAMS_DIR / "DV_test.yaml", quiet_logger, seed=7)
    assert a != b


def test_graph_override_reaches_compiled_metadata(quiet_logger):
    compiled = compile_program(
        PROGRAMS_DIR / "DV_test.yaml", quiet_logger, seed=42, graph_override="other.json"
    )
    assert compiled["metadata"]["graph_layout"] == "other.json"


# ---------------------------------------------------------------------------
# Compiler unit fixtures
# ---------------------------------------------------------------------------
@pytest.fixture
def treatments():
    defaults = dict(TRANSFER_DEFAULTS)
    return [
        Treatment(
            {
                "name": "A",
                "vials": ["a1", "a2"],
                "stages": [{"stage": "s1", "source": "solvent", "volume": 1.0}],
            },
            defaults,
        ),
        Treatment(
            {
                "name": "B",
                "vials": ["b1", "b2", "b3"],
                "draw_speed": 0.5,
                "stages": [
                    {"stage": "s1", "source": "reagent", "volume": 2.0, "clean_count": 9},
                    {"stage": "s2", "source": "reagent", "volume": 3.0},
                ],
            },
            defaults,
        ),
    ]


def make_compiler(treatments, quiet_logger, order="replicate", seed=42, actions=None):
    stage = ExperimentStage({"stage": "s1", "at": "0s", "actions": actions or []})
    return ExperimentCompiler(
        stages=[stage],
        treatments=treatments,
        global_defaults=dict(TRANSFER_DEFAULTS),
        transfer_order=order,
        rng=random.Random(seed),
        logger=quiet_logger,
    )


def destinations(compiled_actions):
    return [a["destination"] for a in compiled_actions]


# ---------------------------------------------------------------------------
# execute_treatment / transfer ordering
# ---------------------------------------------------------------------------
def test_replicate_order_interleaves_treatments(treatments, quiet_logger):
    c = make_compiler(treatments, quiet_logger, order="replicate")
    assert destinations(c._compile_execute_treatment("s1")) == ["a1", "b1", "a2", "b2", "b3"]


def test_treatment_order_groups_by_treatment(treatments, quiet_logger):
    c = make_compiler(treatments, quiet_logger, order="treatment")
    assert destinations(c._compile_execute_treatment("s1")) == ["a1", "a2", "b1", "b2", "b3"]


def test_random_order_is_a_permutation_of_treatment_order(treatments, quiet_logger):
    ordered = make_compiler(treatments, quiet_logger, order="treatment")._compile_execute_treatment("s1")
    shuffled = make_compiler(treatments, quiet_logger, order="random")._compile_execute_treatment("s1")
    assert sorted(destinations(shuffled)) == sorted(destinations(ordered))


def test_random_order_is_seed_stable(treatments, quiet_logger):
    a = make_compiler(treatments, quiet_logger, order="random", seed=42)._compile_execute_treatment("s1")
    b = make_compiler(treatments, quiet_logger, order="random", seed=42)._compile_execute_treatment("s1")
    assert destinations(a) == destinations(b)


def test_unknown_transfer_order_falls_back_to_replicate(treatments, quiet_logger):
    c = make_compiler(treatments, quiet_logger, order="bogus")
    assert destinations(c._compile_execute_treatment("s1")) == ["a1", "b1", "a2", "b2", "b3"]


def test_only_participating_treatments_are_compiled(treatments, quiet_logger):
    c = make_compiler(treatments, quiet_logger, order="treatment")
    assert destinations(c._compile_execute_treatment("s2")) == ["b1", "b2", "b3"]


def test_stage_with_no_active_treatments_compiles_to_nothing(treatments, quiet_logger):
    c = make_compiler(treatments, quiet_logger)
    assert c._compile_execute_treatment("s_absent") == []


def test_execute_treatment_carries_the_inherited_parameters(treatments, quiet_logger):
    c = make_compiler(treatments, quiet_logger, order="treatment")
    b1 = c._compile_execute_treatment("s1")[2]
    assert b1["treatment"] == "B"
    assert b1["source"] == "reagent"
    assert b1["volume_mL"] == 2.0
    assert b1["draw_speed"] == 0.5      # treatment-level override
    assert b1["clean_count"] == 9       # stage-level override
    assert set(TRANSFER_DEFAULTS).issubset(b1)


# ---------------------------------------------------------------------------
# compile_actions — per-action-type branches
# ---------------------------------------------------------------------------
def compile_one(quiet_logger, action, treatments=()):
    compiler = make_compiler(list(treatments), quiet_logger)
    return compiler.compile_actions([action], "s1")


def test_heat_stir_coerces_numbers(quiet_logger):
    out = compile_one(quiet_logger, {"action": "heat_stir", "hotplate": "HP", "temp": "60", "rpm": "400"})
    assert out == [{"action": "heat_stir", "hotplate": "HP", "temp": 60, "rpm": 400}]


def test_explicit_transfer_fills_defaults_from_globals(quiet_logger):
    out = compile_one(
        quiet_logger,
        {"action": "transfer", "source": "A", "destination": "B", "volume_mL": "1", "clean_count": 0},
    )
    assert out[0]["volume_mL"] == 1.0
    assert out[0]["clean_count"] == 0
    assert out[0]["draw_speed"] == TRANSFER_DEFAULTS["draw_speed"]
    assert "treatment" not in out[0]


def test_slack_alert_and_manual_intervention(quiet_logger):
    assert compile_one(quiet_logger, {"action": "slack_alert", "message": "hi"}) == [
        {"action": "slack_alert", "message": "hi"}
    ]
    assert compile_one(quiet_logger, {"action": "manual_intervention", "message": "go"}) == [
        {"action": "manual_intervention", "message": "go"}
    ]


def test_exchange_atmosphere_defaults(quiet_logger):
    out = compile_one(quiet_logger, {"action": "exchange_atmosphere", "vessel": "V"})
    assert out == [
        {
            "action": "exchange_atmosphere",
            "vessel": "V",
            "method": "auto",
            "cycles": 3,
            "delay": 5.0,
            "vacuum_time": None,
        }
    ]


def test_exchange_atmosphere_null_vacuum_time_replays_without_crashing(quiet_logger):
    """A compiled plan carries 'vacuum_time: null'; recompiling it must not float(None)."""
    out = compile_one(
        quiet_logger,
        {"action": "exchange_atmosphere", "vessel": "V", "vacuum_time": None},
    )
    assert out[0]["vacuum_time"] is None


def test_exchange_atmosphere_optional_fields_only_when_present(quiet_logger):
    out = compile_one(
        quiet_logger,
        {
            "action": "exchange_atmosphere",
            "vessel": "V",
            "pump_id": "P",
            "volume_mL": "2",
            "speed": "4",
            "flush_time": "10",
            "vacuum_time": "30",
        },
    )[0]
    assert (out["pump_id"], out["volume_mL"], out["speed"], out["flush_time"]) == ("P", 2.0, 4.0, 10.0)
    assert out["vacuum_time"] == 30.0


def test_gas_connection_coerces_booleans(quiet_logger):
    out = compile_one(quiet_logger, {"action": "gas_connection", "vessel": "V", "refill": 1})
    assert out == [{"action": "gas_connection", "vessel": "V", "refill": True, "vacuum": False}]


def test_delay_duration_is_stringified(quiet_logger):
    assert compile_one(quiet_logger, {"action": "delay", "duration": "5m"}) == [
        {"action": "delay", "duration": "5m"}
    ]


def test_await_command_variants(quiet_logger):
    assert compile_one(quiet_logger, {"action": "await_command"}) == [{"action": "await_command"}]
    assert compile_one(quiet_logger, {"action": "await_command", "dummy": True}) == [
        {"action": "await_command", "dummy": True}
    ]
    out = compile_one(
        quiet_logger,
        {"action": "await_command", "poll_interval": "3", "command_file": "/tmp/x.yaml"},
    )
    assert out == [{"action": "await_command", "poll_interval": 3.0, "command_file": "/tmp/x.yaml"}]


def test_exit_await_command_preserves_dummy_marker(quiet_logger):
    assert compile_one(quiet_logger, {"action": "exit_await_command"}) == [
        {"action": "exit_await_command"}
    ]
    assert compile_one(quiet_logger, {"action": "exit_await_command", "dummy": True}) == [
        {"action": "exit_await_command", "dummy": True}
    ]


def test_unknown_action_is_skipped(quiet_logger):
    assert compile_one(quiet_logger, {"action": "teleport"}) == []
    assert compile_one(quiet_logger, {"no_action_key": True}) == []


# ---------------------------------------------------------------------------
# compile() envelope
# ---------------------------------------------------------------------------
def test_compile_emits_stage_envelope(treatments, quiet_logger):
    compiler = make_compiler(
        treatments, quiet_logger, order="treatment", actions=[{"action": "execute_treatment"}]
    )
    compiler.stages[0].offset_seconds = 5445.0
    out = compiler.compile()
    assert len(out) == 1
    assert out[0]["stage"] == "s1"
    assert out[0]["at"] == "1h30m45s"
    assert len(out[0]["actions"]) == 5


# ---------------------------------------------------------------------------
# action_description
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "compiled,expected",
    [
        ({"action": "transfer", "treatment": "A", "source": "s", "destination": "v1"}, "transfer (A → v1)"),
        ({"action": "transfer", "source": "s", "destination": "v1"}, "transfer (s → v1)"),
        ({"action": "heat_stir", "hotplate": "HP", "temp": 60, "rpm": 400}, "heat_stir (HP, 60°C, 400 rpm)"),
        ({"action": "delay", "duration": "5m"}, "delay (5m)"),
        ({"action": "exchange_atmosphere", "vessel": "V"}, "exchange_atmosphere (V)"),
        ({"action": "gas_connection", "vessel": "V"}, "gas_connection (V)"),
        ({"action": "await_command"}, "await_command (live command loop)"),
        ({"action": "await_command", "dummy": True}, "await_command (replayed session marker)"),
        ({"action": "exit_await_command"}, "exit_await_command"),
        ({"action": "slack_alert", "message": "hi"}, "slack_alert"),
        ({}, "unknown"),
    ],
)
def test_action_description(compiled, expected):
    assert action_description(compiled) == expected
