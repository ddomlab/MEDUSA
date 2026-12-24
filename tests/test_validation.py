"""
Tests for medusa_runner.validation — one case per error branch of validate_yaml,
plus the KeyError crash on a stage entry that is missing its 'stage' key.
"""

import pytest

from medusa_runner.validation import load_yaml, validate_yaml

from conftest import error_matching, minimal_cfg, write_program


# ---------------------------------------------------------------------------
# Baseline
# ---------------------------------------------------------------------------
def test_minimal_config_is_valid():
    assert validate_yaml(minimal_cfg()) == []


def test_load_yaml_round_trips_a_file(tmp_path):
    path = write_program(tmp_path, minimal_cfg())
    assert validate_yaml(load_yaml(path)) == []


# ---------------------------------------------------------------------------
# Missing top-level keys
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("missing", ["metadata", "experiment", "treatments"])
def test_missing_top_level_key(missing):
    cfg = minimal_cfg()
    del cfg[missing]
    errors = validate_yaml(cfg)
    assert error_matching(errors, f"Missing required top-level key: '{missing}'")


def test_missing_top_level_keys_short_circuit():
    """Structural errors return immediately — no downstream checks are attempted."""
    errors = validate_yaml({})
    assert len(errors) == 3
    assert all("Missing required top-level key" in e for e in errors)


# ---------------------------------------------------------------------------
# Experiment stage branches
# ---------------------------------------------------------------------------
def test_stage_missing_at():
    cfg = minimal_cfg()
    del cfg["experiment"][0]["at"]
    errors = validate_yaml(cfg)
    assert error_matching(errors, "Stage 's1' is missing 'at' key")


def test_stage_at_is_unparseable():
    cfg = minimal_cfg()
    cfg["experiment"][0]["at"] = "tomorrow"
    errors = validate_yaml(cfg)
    assert error_matching(errors, "Cannot parse duration: 'tomorrow'")


@pytest.mark.parametrize("field", ["hotplate", "temp", "rpm"])
def test_heat_stir_missing_field(field):
    action = {"action": "heat_stir", "hotplate": "HP1", "temp": 60, "rpm": 400}
    del action[field]
    cfg = minimal_cfg()
    cfg["experiment"][0]["actions"] = [action]
    errors = validate_yaml(cfg)
    assert error_matching(errors, f"heat_stir action in stage 's1' missing '{field}'")


@pytest.mark.parametrize("field", ["source", "destination", "volume_mL"])
def test_transfer_missing_field(field):
    action = {"action": "transfer", "source": "A", "destination": "B", "volume_mL": 1.0}
    del action[field]
    cfg = minimal_cfg()
    cfg["experiment"][0]["actions"] = [action]
    errors = validate_yaml(cfg)
    assert error_matching(errors, f"transfer action in stage 's1' missing '{field}'")


def test_slack_alert_missing_message():
    cfg = minimal_cfg()
    cfg["experiment"][0]["actions"] = [{"action": "slack_alert"}]
    errors = validate_yaml(cfg)
    assert error_matching(errors, "slack_alert in stage 's1' missing 'message'")


def test_manual_intervention_missing_message():
    cfg = minimal_cfg()
    cfg["experiment"][0]["actions"] = [{"action": "manual_intervention"}]
    errors = validate_yaml(cfg)
    assert error_matching(errors, "manual_intervention in stage 's1' missing 'message'")


def test_unknown_action_types_are_not_validation_errors():
    """Unknown/optional action types are the compiler's problem, not validation's."""
    cfg = minimal_cfg()
    cfg["experiment"][0]["actions"] = [
        {"action": "execute_treatment"},
        {"action": "delay", "duration": "5s"},
        {"action": "something_invented"},
    ]
    assert validate_yaml(cfg) == []


# ---------------------------------------------------------------------------
# Treatment branches
# ---------------------------------------------------------------------------
def test_treatment_missing_name():
    cfg = minimal_cfg()
    del cfg["treatments"][0]["name"]
    errors = validate_yaml(cfg)
    assert error_matching(errors, "A treatment entry is missing the 'name' key")


def test_treatment_without_vials_or_prefix():
    cfg = minimal_cfg()
    del cfg["treatments"][0]["vials"]
    errors = validate_yaml(cfg)
    assert error_matching(errors, "must define either")


def test_treatment_with_prefix_and_replicates_is_valid():
    cfg = minimal_cfg()
    treatment = cfg["treatments"][0]
    del treatment["vials"]
    treatment["vial_prefix"] = "V"
    treatment["num_replicates"] = 3
    assert validate_yaml(cfg) == []


def test_treatment_with_prefix_but_no_replicates_is_invalid():
    cfg = minimal_cfg()
    treatment = cfg["treatments"][0]
    del treatment["vials"]
    treatment["vial_prefix"] = "V"
    errors = validate_yaml(cfg)
    assert error_matching(errors, "must define either")


def test_treatment_stage_missing_stage_key():
    cfg = minimal_cfg()
    del cfg["treatments"][0]["stages"][0]["stage"]
    errors = validate_yaml(cfg)
    assert error_matching(errors, "in treatment 't1' is missing 'stage'")


def test_treatment_references_unknown_stage():
    cfg = minimal_cfg()
    cfg["treatments"][0]["stages"][0]["stage"] = "nope"
    errors = validate_yaml(cfg)
    assert error_matching(errors, "references unknown stage 'nope'")


def test_treatment_stage_missing_source():
    cfg = minimal_cfg()
    del cfg["treatments"][0]["stages"][0]["source"]
    errors = validate_yaml(cfg)
    assert error_matching(errors, "stage 's1' missing 'source'")


def test_treatment_stage_missing_volume():
    cfg = minimal_cfg()
    del cfg["treatments"][0]["stages"][0]["volume"]
    errors = validate_yaml(cfg)
    assert error_matching(errors, "stage 's1' missing 'volume'")


def test_multiple_errors_are_all_reported():
    cfg = minimal_cfg()
    cfg["experiment"][0]["at"] = "soon"
    cfg["experiment"][0]["actions"] = [{"action": "slack_alert"}]
    del cfg["treatments"][0]["name"]
    del cfg["treatments"][0]["stages"][0]["volume"]
    errors = validate_yaml(cfg)
    assert len(errors) == 4


# ---------------------------------------------------------------------------
# Malformed structure is reported, never raised
# ---------------------------------------------------------------------------
def test_stage_entry_missing_stage_key_is_a_validation_error():
    cfg = minimal_cfg()
    del cfg["experiment"][0]["stage"]
    errors = validate_yaml(cfg)
    assert error_matching(errors, "A stage entry is missing the 'stage' key")


def test_empty_experiment_block_is_a_validation_error():
    cfg = minimal_cfg()
    cfg["experiment"] = None
    assert error_matching(validate_yaml(cfg), "must be a list of entries")


def test_non_mapping_top_level_is_a_validation_error():
    assert error_matching(validate_yaml(["a", "b"]), "must parse to a mapping")


@pytest.mark.parametrize("key", ["experiment", "treatments"])
@pytest.mark.parametrize("value", [None, 7, "text", {"a": 1}])
def test_non_list_experiment_or_treatments_is_a_validation_error(key, value):
    cfg = minimal_cfg()
    cfg[key] = value
    assert error_matching(validate_yaml(cfg), f"Top-level key '{key}' must be a list")


def test_non_mapping_stage_entry_is_a_validation_error():
    cfg = minimal_cfg()
    cfg["experiment"] = ["stage1"]
    assert error_matching(validate_yaml(cfg), "A stage entry is not a mapping")


def test_non_mapping_treatment_entry_is_a_validation_error():
    cfg = minimal_cfg()
    cfg["treatments"] = ["t1"]
    assert error_matching(validate_yaml(cfg), "A treatment entry is not a mapping")


def test_empty_actions_block_is_not_an_error():
    cfg = minimal_cfg()
    cfg["experiment"][0]["actions"] = None
    assert validate_yaml(cfg) == []


def test_non_list_actions_is_a_validation_error():
    cfg = minimal_cfg()
    cfg["experiment"][0]["actions"] = 5
    assert error_matching(validate_yaml(cfg), "must be a list")


def test_non_mapping_action_is_a_validation_error():
    cfg = minimal_cfg()
    cfg["experiment"][0]["actions"] = ["heat_stir"]
    assert error_matching(validate_yaml(cfg), "is not a mapping")


def test_empty_treatment_stages_block_is_not_an_error():
    cfg = minimal_cfg()
    cfg["treatments"][0]["stages"] = None
    assert validate_yaml(cfg) == []


def test_non_list_treatment_stages_is_a_validation_error():
    cfg = minimal_cfg()
    cfg["treatments"][0]["stages"] = 7
    assert error_matching(validate_yaml(cfg), "must be a list")


def test_non_mapping_treatment_stage_is_a_validation_error():
    cfg = minimal_cfg()
    cfg["treatments"][0]["stages"] = ["x"]
    assert error_matching(validate_yaml(cfg), "is not a mapping")
