"""YAML loading and lightweight structural validation of experiment files."""

from pathlib import Path
from typing import Dict, List

import yaml

from .utils import parse_duration


def load_yaml(path: Path) -> Dict:
    """Load and parse a YAML experiment file."""
    with open(path, "r") as f:
        return yaml.safe_load(f)


def validate_yaml(cfg: Dict) -> List[str]:
    """
    Lightweight validation of the experiment YAML.
    Checks:
    - Required top-level keys present.
    - All stage names referenced in treatments exist in experiment.
    - All treatment entries have required fields.
    - All stage actions have required fields.
    Args:
        cfg: Parsed YAML dict.
    Returns:
        List of validation error strings. Empty list means valid.
    """
    errors = []
    for key in ("metadata", "experiment", "treatments"):
        if key not in cfg:
            errors.append(f"Missing required top-level key: '{key}'.")
    if errors:
        return errors  # Can't continue without structure
    # Collect valid stage names
    stage_names = {s["stage"] for s in cfg["experiment"]}
    # Validate experiment stages
    for stage in cfg["experiment"]:
        if "stage" not in stage:
            errors.append("A stage entry is missing the 'stage' key.")
        if "at" not in stage:
            errors.append(f"Stage '{stage.get('stage', '?')}' is missing 'at' key.")
        else:
            try:
                parse_duration(stage["at"])
            except ValueError as e:
                errors.append(str(e))
        for action in stage.get("actions", []):
            action_type = action.get("action")
            if action_type == "heat_stir":
                for field in ("hotplate", "temp", "rpm"):
                    if field not in action:
                        errors.append(f"heat_stir action in stage '{stage.get('stage')}' missing '{field}'.")
            elif action_type == "transfer":
                for field in ("source", "destination", "volume_mL"):
                    if field not in action:
                        errors.append(f"transfer action in stage '{stage.get('stage')}' missing '{field}'.")
            elif action_type == "slack_alert":
                if "message" not in action:
                    errors.append(f"slack_alert in stage '{stage.get('stage')}' missing 'message'.")
            elif action_type == "manual_intervention":
                if "message" not in action:
                    errors.append(f"manual_intervention in stage '{stage.get('stage')}' missing 'message'.")
    # Validate treatments
    for treatment in cfg.get("treatments", []):
        if "name" not in treatment:
            errors.append("A treatment entry is missing the 'name' key.")
        has_prefix = "vial_prefix" in treatment and "num_replicates" in treatment
        has_explicit = "vials" in treatment
        if not has_prefix and not has_explicit:
            errors.append(
                f"Treatment '{treatment.get('name', '?')}' must define either "
                f"(vial_prefix + num_replicates) or vials."
            )
        for ts in treatment.get("stages", []):
            if "stage" not in ts:
                errors.append(
                    f"A stage entry in treatment '{treatment.get('name', '?')}' is missing 'stage'."
                )
            elif ts["stage"] not in stage_names:
                errors.append(
                    f"Treatment '{treatment.get('name', '?')}' references unknown stage '{ts['stage']}'."
                )
            if "source" not in ts:
                errors.append(
                    f"Treatment '{treatment.get('name', '?')}' stage '{ts.get('stage', '?')}' missing 'source'."
                )
            if "volume" not in ts:
                errors.append(
                    f"Treatment '{treatment.get('name', '?')}' stage '{ts.get('stage', '?')}' missing 'volume'."
                )
    return errors
