"""Experiment model classes: transfer defaults, treatments, and stages."""
from typing import Any, Dict, List

from .utils import parse_duration

# ---------------------------------------------------------------------------
# Constants — transfer defaults
# ---------------------------------------------------------------------------
TRANSFER_DEFAULTS: Dict[str, Any] = {
    "pump_id": "Pump",
    "draw_speed": 1.0,       # mL/min
    "dispense_speed": 1.0,   # mL/min
    "clean_count": 3,
    "rinse": False,
    "rinse_volume": 2.5,     # mL
    "rinse_source": "rinse_solvent",
    "rinse_speed": 4.0,      # mL/min
    "flush": False,
    "flush_speed": 4.0,      # mL/min
    "flush_volume": 5.0,     # mL
    "consider_dead_volume": False,  # Whether to consider dead volume in transfers
    "transfer_multiplier": 1.0,     # Calibration multiplier for transfer volumes
    "transfer_offset": 0.0,         # Calibration offset for transfer volumes
}


class Treatment:
    """
    Represents a single experimental treatment with its vials and per-stage transfer parameters.
    """
    def __init__(self, cfg: Dict, global_defaults: Dict):
        self.name: str = cfg["name"]
        # Resolve vial list
        if "vials" in cfg:
            self.vials: List[str] = list(cfg["vials"])
        else:
            prefix = cfg["vial_prefix"]
            n = int(cfg["num_replicates"])
            self.vials = [f"{prefix}{i+1}" for i in range(n)]
        # Merge transfer params: global defaults -> treatment-level overrides
        treatment_overrides = {
            k: cfg[k]
            for k in TRANSFER_DEFAULTS
            if k in cfg
        }
        self.transfer_params: Dict[str, Any] = {**global_defaults, **treatment_overrides}
        # Build stage lookup: stage_name -> {source, volume}
        STAGE_OVERRIDABLE_PARAMS = set(TRANSFER_DEFAULTS.keys()) - {"source", "volume"}
        self.stages: Dict[str, Dict] = {
            s["stage"]: {
                "source": s["source"],
                "volume": float(s["volume"]),
                **{k: s[k] for k in STAGE_OVERRIDABLE_PARAMS if k in s}
            }
            for s in cfg.get("stages", [])
        }

    def participates_in(self, stage_name: str) -> bool:
        return stage_name in self.stages

    def stage_params(self, stage_name: str) -> Dict:
        """Returns merged transfer params + source/volume for the given stage."""
        return {**self.transfer_params, **self.stages[stage_name]}


class ExperimentStage:
    """Represents a single named stage from the experiment section."""
    def __init__(self, cfg: Dict):
        self.name: str = cfg["stage"]
        self.offset_seconds: float = parse_duration(cfg["at"])
        self.actions: List[Dict] = cfg.get("actions", [])
