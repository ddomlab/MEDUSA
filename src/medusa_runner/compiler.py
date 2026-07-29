"""
Pre-compilation pass: resolve raw experiment YAML into flat action dicts.
No hardware side effects — the compiled plan is what the executor runs and
what gets published for the web monitor / medusa-tui.
"""

import logging
import random
from datetime import datetime
from pathlib import Path
from typing import Dict, List

import yaml

from .models import TRANSFER_DEFAULTS, ExperimentStage, Treatment
from .utils import seconds_to_duration_str


class ExperimentCompiler:
    """
    Compiles experiment stages and treatments into resolved per-stage action lists.
    Args:
        stages: Stages sorted by offset.
        treatments: Parsed Treatment objects.
        global_defaults: Transfer defaults after metadata-level overrides.
        transfer_order: 'replicate', 'treatment', or 'random'.
        rng: RNG used for 'random' transfer order (seeded for reproducibility).
        logger: Logger instance.
    """

    def __init__(
        self,
        stages: List[ExperimentStage],
        treatments: List[Treatment],
        global_defaults: Dict,
        transfer_order: str,
        rng: random.Random,
        logger: logging.Logger,
    ):
        self.stages = stages
        self.treatments = treatments
        self.global_defaults = global_defaults
        self.transfer_order = transfer_order
        self.rng = rng
        self.logger = logger

    def compile(self) -> List[Dict]:
        """
        Compile every stage into resolved action dicts.
        Returns a list of {stage, at, actions} entries in schedule order.
        """
        return [
            {
                "stage": stage.name,
                "at": seconds_to_duration_str(stage.offset_seconds),
                "actions": self._compile_stage_actions(stage),
            }
            for stage in self.stages
        ]

    def _compile_execute_treatment(self, stage_name: str) -> List[Dict]:
        """Resolve execute_treatment into per-vial transfer dicts without issuing hardware calls."""
        compiled = []
        active = [t for t in self.treatments if t.participates_in(stage_name)]
        if not active:
            self.logger.info(f"No treatments active at stage '{stage_name}'.")
            return compiled
        max_replicates = max(len(t.vials) for t in active)
        if self.transfer_order == "replicate":
            pairs = [(t, i) for i in range(max_replicates) for t in active if i < len(t.vials)]
        elif self.transfer_order == "treatment":
            pairs = [(t, i) for t in active for i in range(len(t.vials))]
        elif self.transfer_order == "random":
            pairs = [(t, i) for t in active for i in range(len(t.vials))]
            self.rng.shuffle(pairs)
        else:
            self.logger.warning(
                f"Unknown transfer_order '{self.transfer_order}'. Falling back to 'replicate'."
            )
            pairs = [(t, i) for i in range(max_replicates) for t in active if i < len(t.vials)]
        for treatment, idx in pairs:
            vial = treatment.vials[idx]
            params = treatment.stage_params(stage_name)
            transfer_params = {k: params[k] for k in TRANSFER_DEFAULTS}
            compiled.append(
                {
                    "action": "transfer",
                    "treatment": treatment.name,
                    "source": params["source"],
                    "destination": vial,
                    "volume_mL": params["volume"],
                    **transfer_params,
                }
            )
        return compiled

    def _compile_stage_actions(self, stage: ExperimentStage) -> List[Dict]:
        """Resolve all raw YAML actions for one stage into compiled dicts. No hardware side effects."""
        return self.compile_actions(stage.actions, stage.name)

    def compile_actions(self, actions: List[Dict], stage_name: str) -> List[Dict]:
        """
        Resolve raw action dicts into compiled dicts. No hardware side effects.
        Also used to compile actions received live during an await_command loop.
        """
        compiled = []
        for action in actions:
            action_type = action.get("action")
            if action_type == "execute_treatment":
                compiled.extend(self._compile_execute_treatment(stage_name))
            elif action_type == "heat_stir":
                compiled.append(
                    {
                        "action": "heat_stir",
                        "hotplate": action["hotplate"],
                        "temp": int(action["temp"]),
                        "rpm": int(action["rpm"]),
                    }
                )
            elif action_type == "transfer":
                transfer_params = {k: action.get(k, self.global_defaults[k]) for k in TRANSFER_DEFAULTS}
                compiled.append(
                    {
                        "action": "transfer",
                        "source": action["source"],
                        "destination": action["destination"],
                        "volume_mL": float(action["volume_mL"]),
                        **transfer_params,
                    }
                )
            elif action_type == "slack_alert":
                compiled.append({"action": "slack_alert", "message": action["message"]})
            elif action_type == "manual_intervention":
                compiled.append({"action": "manual_intervention", "message": action["message"]})
            elif action_type == "exchange_atmosphere":
                c: Dict = {
                    "action": "exchange_atmosphere",
                    "vessel": action["vessel"],
                    "method": action.get("method", "auto"),
                    "cycles": int(action.get("cycles", 3)),
                    "delay": float(action.get("delay", 5)),
                    # .get() so a compiled 'vacuum_time: null' replays without a float(None) crash
                    "vacuum_time": float(action["vacuum_time"])
                    if action.get("vacuum_time") is not None
                    else None,
                }
                if "pump_id" in action:
                    c["pump_id"] = action["pump_id"]
                if "volume_mL" in action:
                    c["volume_mL"] = float(action["volume_mL"])
                if "speed" in action:
                    c["speed"] = float(action["speed"])
                if "flush_time" in action:
                    c["flush_time"] = float(action["flush_time"])
                compiled.append(c)
            elif action_type == "gas_connection":
                compiled.append(
                    {
                        "action": "gas_connection",
                        "vessel": action["vessel"],
                        "refill": bool(action.get("refill", False)),
                        "vacuum": bool(action.get("vacuum", False)),
                    }
                )
            elif action_type == "delay":
                compiled.append({"action": "delay", "duration": str(action["duration"])})
            elif action_type == "await_command":
                # 'dummy: true' marks a replayed (already-executed) session marker —
                # preserved so replaying a compiled plan never re-enters the loop.
                c = {"action": "await_command"}
                if action.get("dummy"):
                    c["dummy"] = True
                if "poll_interval" in action:
                    c["poll_interval"] = float(action["poll_interval"])
                if "command_file" in action:
                    c["command_file"] = str(action["command_file"])
                compiled.append(c)
            elif action_type == "exit_await_command":
                c = {"action": "exit_await_command"}
                if action.get("dummy"):
                    c["dummy"] = True
                compiled.append(c)
            else:
                self.logger.warning(f"Unknown action type: '{action_type}'. Skipping.")
        return compiled


def action_description(compiled: Dict) -> str:
    """Return a short human-readable description of a compiled action for step logging."""
    action_type = compiled.get("action", "unknown")
    if action_type == "transfer":
        if "treatment" in compiled:
            return f"transfer ({compiled['treatment']} → {compiled['destination']})"
        return f"transfer ({compiled['source']} → {compiled['destination']})"
    if action_type == "heat_stir":
        return f"heat_stir ({compiled['hotplate']}, {compiled['temp']}°C, {compiled['rpm']} rpm)"
    if action_type == "delay":
        return f"delay ({compiled['duration']})"
    if action_type == "exchange_atmosphere":
        return f"exchange_atmosphere ({compiled['vessel']})"
    if action_type == "gas_connection":
        return f"gas_connection ({compiled['vessel']})"
    if action_type == "await_command":
        return (
            "await_command (replayed session marker)"
            if compiled.get("dummy")
            else "await_command (live command loop)"
        )
    if action_type == "exit_await_command":
        return "exit_await_command"
    return action_type


def write_compiled_yaml(path: Path, metadata: Dict, compiled_stages: List[Dict]) -> None:
    """Write a compiled stage plan to a YAML file at the given path."""
    output = {
        "metadata": {**metadata, "compiled_at": datetime.now().isoformat()},
        "stages": compiled_stages,
    }
    with open(path, "w") as f:
        yaml.dump(output, f, default_flow_style=False, sort_keys=False, allow_unicode=True)
