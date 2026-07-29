"""
Tests for medusa_runner.models — the transfer-parameter inheritance chain
(global defaults -> treatment-level overrides -> stage-entry overrides) and
vial-list resolution.
"""
import pytest

from medusa_runner.models import TRANSFER_DEFAULTS, ExperimentStage, Treatment


def globals_with(**overrides):
    """Global defaults after metadata-level overrides, as the runner builds them."""
    return {**TRANSFER_DEFAULTS, **overrides}


# ---------------------------------------------------------------------------
# Vial resolution
# ---------------------------------------------------------------------------
def test_explicit_vials_are_used_verbatim():
    t = Treatment({"name": "t", "vials": ["A", "B", "C"]}, globals_with())
    assert t.vials == ["A", "B", "C"]


def test_vial_prefix_and_replicates_are_one_indexed():
    t = Treatment({"name": "t", "vial_prefix": "Vial#", "num_replicates": 3}, globals_with())
    assert t.vials == ["Vial#1", "Vial#2", "Vial#3"]


def test_num_replicates_is_coerced_from_string():
    t = Treatment({"name": "t", "vial_prefix": "V", "num_replicates": "2"}, globals_with())
    assert t.vials == ["V1", "V2"]


def test_explicit_vials_win_over_prefix():
    cfg = {"name": "t", "vials": ["X"], "vial_prefix": "V", "num_replicates": 5}
    assert Treatment(cfg, globals_with()).vials == ["X"]


def test_vials_list_is_copied_not_aliased():
    source = ["A", "B"]
    t = Treatment({"name": "t", "vials": source}, globals_with())
    source.append("C")
    assert t.vials == ["A", "B"]


# ---------------------------------------------------------------------------
# Inheritance level 1: global defaults
# ---------------------------------------------------------------------------
def test_treatment_inherits_all_global_defaults():
    t = Treatment({"name": "t", "vials": ["A"]}, globals_with())
    assert t.transfer_params == TRANSFER_DEFAULTS


def test_metadata_level_global_override_reaches_the_treatment():
    t = Treatment({"name": "t", "vials": ["A"]}, globals_with(draw_speed=0.2, clean_count=0))
    assert t.transfer_params["draw_speed"] == 0.2
    assert t.transfer_params["clean_count"] == 0
    assert t.transfer_params["dispense_speed"] == TRANSFER_DEFAULTS["dispense_speed"]


def test_global_defaults_dict_is_not_mutated_by_a_treatment():
    defaults = globals_with()
    Treatment({"name": "t", "vials": ["A"], "draw_speed": 9.9}, defaults)
    assert defaults["draw_speed"] == TRANSFER_DEFAULTS["draw_speed"]


# ---------------------------------------------------------------------------
# Inheritance level 2: treatment-level overrides
# ---------------------------------------------------------------------------
def test_treatment_override_beats_global():
    t = Treatment(
        {"name": "t", "vials": ["A"], "draw_speed": 5.0, "rinse": True},
        globals_with(draw_speed=0.2),
    )
    assert t.transfer_params["draw_speed"] == 5.0
    assert t.transfer_params["rinse"] is True


def test_unknown_treatment_keys_are_not_promoted_to_transfer_params():
    t = Treatment({"name": "t", "vials": ["A"], "colour": "blue"}, globals_with())
    assert "colour" not in t.transfer_params


# ---------------------------------------------------------------------------
# Inheritance level 3: stage-entry overrides
# ---------------------------------------------------------------------------
def make_treatment():
    return Treatment(
        {
            "name": "t",
            "vials": ["A", "B"],
            "draw_speed": 5.0,
            "rinse": True,
            "stages": [
                {"stage": "s1", "source": "solvent", "volume": 1.75},
                {"stage": "s2", "source": "reagent", "volume": "0.5", "draw_speed": 0.1, "clean_count": 7},
            ],
        },
        globals_with(draw_speed=0.2, dispense_speed=0.2),
    )


def test_full_inheritance_chain():
    """s2 overrides the treatment, which overrode the global, which came from TRANSFER_DEFAULTS."""
    params = make_treatment().stage_params("s2")
    assert params["draw_speed"] == 0.1                                    # stage entry
    assert params["rinse"] is True                                        # treatment
    assert params["dispense_speed"] == 0.2                                # metadata global
    assert params["rinse_speed"] == TRANSFER_DEFAULTS["rinse_speed"]      # package default


def test_stage_without_overrides_falls_back_to_treatment_params():
    params = make_treatment().stage_params("s1")
    assert params["draw_speed"] == 5.0
    assert params["clean_count"] == TRANSFER_DEFAULTS["clean_count"]


def test_stage_params_carry_source_and_volume():
    params = make_treatment().stage_params("s1")
    assert params["source"] == "solvent"
    assert params["volume"] == 1.75


def test_stage_volume_is_coerced_to_float():
    volume = make_treatment().stage_params("s2")["volume"]
    assert isinstance(volume, float)
    assert volume == 0.5


def test_stage_override_does_not_leak_into_other_stages():
    t = make_treatment()
    assert t.stage_params("s2")["clean_count"] == 7
    assert t.stage_params("s1")["clean_count"] == TRANSFER_DEFAULTS["clean_count"]


def test_stage_params_does_not_mutate_treatment_params():
    t = make_treatment()
    t.stage_params("s2")
    assert t.transfer_params["draw_speed"] == 5.0
    assert "source" not in t.transfer_params


# ---------------------------------------------------------------------------
# Stage participation
# ---------------------------------------------------------------------------
def test_participates_in():
    t = make_treatment()
    assert t.participates_in("s1")
    assert t.participates_in("s2")
    assert not t.participates_in("s3")


def test_treatment_with_no_stages_participates_in_nothing():
    t = Treatment({"name": "t", "vials": ["A"]}, globals_with())
    assert t.stages == {}
    assert not t.participates_in("s1")


def test_stage_params_for_unknown_stage_raises():
    with pytest.raises(KeyError):
        make_treatment().stage_params("s3")


# ---------------------------------------------------------------------------
# ExperimentStage
# ---------------------------------------------------------------------------
def test_experiment_stage_parses_offset_and_actions():
    stage = ExperimentStage({"stage": "s1", "at": "1h30m", "actions": [{"action": "delay"}]})
    assert stage.name == "s1"
    assert stage.offset_seconds == 5400.0
    assert stage.actions == [{"action": "delay"}]


def test_experiment_stage_actions_default_to_empty():
    assert ExperimentStage({"stage": "s1", "at": "0s"}).actions == []


def test_experiment_stage_rejects_unparseable_offset():
    with pytest.raises(ValueError, match="Cannot parse duration"):
        ExperimentStage({"stage": "s1", "at": "later"})
