"""
MedusaYAML.py
-------------
YAML-based instruction interpreter for the MEDUSA laboratory automation platform.
Usage:
    python3 .py experiment.yaml
    python3 experimentrunner.py experiment.yaml --output experiment_compiled.yaml
    python3 experimentrunner.py experiment.yaml --sim
    python3 experimentrunner.py experiment.yaml --sim --output experiment_compiled.yaml
AI-generated (Claude Sonnet 4.6, 2026-02-24). Reviewed and edited by Kyle Hollars.
"""
__author__ = "AI-generated via Claude Sonnet 4.6", "Kyle Hollars"
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import time
import random
import logging
import argparse
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlencode
import yaml
# ---------------------------------------------------------------------------
# Optional imports — Medusa and Slack are only needed for live runs
# ---------------------------------------------------------------------------
try:
    from medusa import Medusa
except ImportError:
    Medusa = None  # type: ignore

try:
    from medusa.sim import build_sim_environment
    MEDUSA_SIM_AVAILABLE = True
except ImportError:
    build_sim_environment = None  # type: ignore
    MEDUSA_SIM_AVAILABLE = False

try:
    import tasks.config.slackbot as slackbot  # type: ignore
    SLACK_AVAILABLE = True
except ImportError:
    SLACK_AVAILABLE = False

import requests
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
    "transfer_multiplier": 1.0, # Calibration multiplier for transfer volumes
    "transfer_offset": 0.0,         # Calibration offset for transfer volumes
}
# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def parse_step_ranges(ranges: List[str], total: int = 0) -> set:
    """
    Parse step range strings into a set of 1-indexed step numbers.
    Accepts individual steps ("3"), closed ranges ("1:5"), and open-ended
    ranges ("3:" = from 3 to end, ":5" = from 1 to 5). Requires `total`
    to resolve open ends; pass 0 to defer validation until total is known.
    """
    steps: set = set()
    for r in ranges:
        if ":" in r:
            parts = r.split(":", 1)
            start = int(parts[0]) if parts[0] else 1
            end = int(parts[1]) if parts[1] else total
            if end == 0:
                raise ValueError(f"Range '{r}' has an open end but total step count is not yet known.")
            if start > end:
                raise ValueError(f"Invalid step range '{r}': start must be <= end.")
            steps.update(range(start, end + 1))
        else:
            steps.add(int(r))
    return steps

def parse_duration(s: str) -> float:
    """
    Parse a duration string into seconds.
    Supports formats: '1h', '30m', '45s', '1h30m', '1h30m45s', '2h15s', etc.
    Args:
        s: Duration string.
    Returns:
        Duration in seconds as a float.
    Raises:
        ValueError: If the string cannot be parsed.
    """
    s = str(s).strip()
    pattern = r'^(?:(\d+(?:\.\d+)?)h)?(?:(\d+(?:\.\d+)?)m)?(?:(\d+(?:\.\d+)?)s)?$'
    m = re.match(pattern, s)
    if not m or not any(m.groups()):
        raise ValueError(f"Cannot parse duration: '{s}'. Expected format like '1h', '30m', '1h30m45s'.")
    hours = float(m.group(1) or 0)
    minutes = float(m.group(2) or 0)
    seconds = float(m.group(3) or 0)
    return hours * 3600 + minutes * 60 + seconds

def setup_logger(log_file: Optional[str], dry_run: bool) -> logging.Logger:
    """
    Configure and return the experiment logger.
    Args:
        log_file: Path to log file, or None for stdout only.
        dry_run: If True, prefix log messages with [DRY RUN].
    Returns:
        Configured Logger instance.
    """
    logger = logging.getLogger("MedusaYAML")
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    fmt = "[%(asctime)s] %(levelname)s — %(message)s"
    datefmt = "%Y-%m-%d %H:%M:%S"
    formatter = logging.Formatter(fmt, datefmt=datefmt)
    ch = logging.StreamHandler(sys.stdout)
    ch.setFormatter(formatter)
    logger.addHandler(ch)
    if log_file:
        log_dir = Path(__file__).parent / "logs"
        log_dir.mkdir(exist_ok=True)
        fh = logging.FileHandler(log_dir / log_file)
        fh.setFormatter(formatter)
        logger.addHandler(fh)
    return logger

def slack_alert(message: str, logger: logging.Logger) -> None:
    """
    Send a Slack message if the integration is available, otherwise log a warning.
    Args:
        message: Message text.
        logger: Logger instance.
    """
    if SLACK_AVAILABLE:
        try:
            slackbot.send_message(message)
        except Exception as e:
            logger.warning(f"Slack alert failed: {e}")
    else:
        logger.warning(f"Slack not available. Would have sent: {message}")
# ---------------------------------------------------------------------------
# YAML loading and validation
# ---------------------------------------------------------------------------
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
                errors.append(f"A stage entry in treatment '{treatment.get('name', '?')}' is missing 'stage'.")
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
# ---------------------------------------------------------------------------
# Experiment model
# ---------------------------------------------------------------------------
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
        STAGE_OVERRIDABLE_PARAMS = {
            "clean_count", "flush_volume", "flush_speed",
            "rinse", "flush", "rinse_volume", "rinse_source", "rinse_speed",
            "draw_speed", "dispense_speed"
        }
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
# ---------------------------------------------------------------------------
# Core interpreter
# ---------------------------------------------------------------------------
class MedusaYAMLInterpreter:
    """
    Loads, validates, and executes a YAML experiment file against the MEDUSA platform.
    Args:
        yaml_path: Path to the YAML experiment file.
        dry_run: If True, no hardware commands are issued; actions are logged only.
        sim: If True, run against the Medusa simulation environment instead of real hardware.
        output_path: If set, write compiled logical-action summary to this path.
        logger: Optional pre-configured logger.
    """
    def __init__(
        self,
        yaml_path: Path,
        dry_run: bool = False,
        sim: bool = False,
        output_path: Optional[Path] = None,
        logger: Optional[logging.Logger] = None,
        yes: bool = False,
        eln_exp_id: Optional[int] = None,
        step_ranges: Optional[List[str]] = None,
        random_seed: Optional[int] = None,
    ):
        self.yaml_path = yaml_path
        self.dry_run = dry_run
        self.sim = sim
        self.output_path = output_path
        self.yes = yes
        self.eln_exp_id = eln_exp_id
        self._step_ranges = step_ranges  # raw range strings; resolved to a set after compilation
        self._step_filter: Optional[set] = None
        self._random_seed = random_seed
        self._rng = random.Random(random_seed)  # isolated RNG — doesn't affect global random state
        self.cfg = load_yaml(yaml_path)
        self.metadata = self.cfg.get("metadata", {})
        log_file = self.metadata.get("log_file") or (
            re.sub(r"[^\w\-]", "_", self.metadata.get("name", "experiment"))
            + datetime.now().strftime("_%y-%m-%d-%H:%M")
            + ".log"
        )
        self.logger = logger or setup_logger(log_file, dry_run=dry_run)
        self._start_time = datetime.now()
        # Validate
        errors = validate_yaml(self.cfg)
        if errors:
            for e in errors:
                self.logger.error(f"Validation error: {e}")
            raise ValueError(f"YAML validation failed with {len(errors)} error(s). See log for details.")
        # Parse stages and treatments
        self.stages: List[ExperimentStage] = sorted(
            [ExperimentStage(s) for s in self.cfg["experiment"]],
            key=lambda s: s.offset_seconds,
        )
        self._global_defaults = deepcopy(TRANSFER_DEFAULTS)
        # Allow metadata-level global default overrides
        for k in TRANSFER_DEFAULTS:
            if k in self.metadata:
                self._global_defaults[k] = self.metadata[k]
        self.treatments: List[Treatment] = [
            Treatment(t, self._global_defaults)
            for t in self.cfg.get("treatments", [])
        ]
        self.medusa: Optional[Any] = None
        self._sim_env: Optional[Any] = None  # MedusaSimulationEnvironment, held for snapshot()
        self._transfer_order: str = self.metadata.get("transfer_order", "replicate")
        # Compiled plan — populated at experiment start before any execution
        self._compiled_stages: List[Dict] = []
        self._plan: List[Dict] = []   # flat list of every compiled action across all stages
        self._current_step: int = 0
        self._total_steps: int = 0

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------
    def run(self) -> None:
        """
        Execute the experiment. Blocks until all stages are complete.
        In dry-run mode, simulates timing without sleeping.
        In sim mode, runs against the Medusa simulation environment.
        """
        if self.sim:
            mode_tag = "[SIM] "
        elif self.dry_run:
            mode_tag = "[DRY RUN] "
        else:
            mode_tag = ""

        self.logger.info(f"{mode_tag}Loading experiment: {self.metadata.get('name', self.yaml_path.name)}")

        if self.sim:
            self._init_medusa_sim()
        elif not self.dry_run:
            self._confirm_start()
            self._init_medusa()

        if self.eln_exp_id is not None:
            self._eln_upload_start()

        # Clear any stale intervention flag files from a previously stopped experiment
        Path("/tmp/medusa_intervention.json").unlink(missing_ok=True)
        Path("/tmp/medusa_intervention.ack").unlink(missing_ok=True)

        # Pre-compile the full action plan and write it to a known location for the web monitor
        self._compile_all_stages()
        if self._step_ranges:
            self._step_filter = parse_step_ranges(self._step_ranges, total=self._total_steps)
        compiled_plan_path = Path("/tmp/medusa_compiled.yaml")
        self._write_compiled_to_path(compiled_plan_path)
        self.logger.info(
            f"Compiled plan written to {compiled_plan_path} "
            f"({self._total_steps} total steps across {len(self.stages)} stages)"
        )
        if self._step_filter is not None:
            active_count = sum(1 for i in range(1, self._total_steps + 1) if i in self._step_filter)
            skipped_count = self._total_steps - active_count
            self.logger.info(
                f"Step filter active: {active_count} steps will execute, "
                f"{skipped_count} will be skipped"
            )

        # Copy the graph layout file so the web monitor always has the current graph
        graph_layout = self.metadata.get("graph_layout")
        if graph_layout:
            graph_src = Path(__file__).parent / "tasks" / graph_layout
            if graph_src.exists():
                shutil.copy2(graph_src, "/tmp/current_graph.json")
                self.logger.info("Graph layout copied to /tmp/current_graph.json")
            else:
                self.logger.warning(f"Graph layout file not found: {graph_src}")

        t0 = time.time()
        self.logger.info(f"{mode_tag}Experiment start time: {datetime.now().isoformat()}")

        for stage in self.stages:
            self._wait_for_stage(stage, t0)
            self._run_stage(stage)

        self.logger.info(f"{mode_tag}All stages complete.")

        if self.output_path:
            self._write_compiled_output()
            if self.sim:
                self._write_sim_snapshot()
        if self.eln_exp_id is not None:
            self._eln_upload_end()



    # ------------------------------------------------------------------
    # Initialisation helpers
    # ------------------------------------------------------------------
    def _confirm_start(self) -> None:
        """Prompt the user to confirm experiment metadata before live execution."""
        print("\n" + "="*60)
        print("  MEDUSA EXPERIMENT — LIVE MODE")
        print("="*60)
        print(f"  Name        : {self.metadata.get('name', 'N/A')}")
        print(f"  Graph layout: {self.metadata.get('graph_layout', 'N/A')}")
        print(f"  Log file    : {self.metadata.get('log_file', 'N/A')}")
        print(f"  Stages      : {len(self.stages)}")
        print(f"  Treatments  : {len(self.treatments)}")
        print(f"  Transfer order: {self._transfer_order}")
        print("="*60)
        if self.yes:
            print("  --yes flag set, skipping confirmation.")
            return
        resp = input("  Start experiment? [yes/no]: ").strip().lower()
        if resp not in ("yes", "y"):
            print("Aborted by user.")
            sys.exit(0)

    def _init_medusa(self) -> None:
        """Instantiate the Medusa hardware object."""
        if Medusa is None:
            raise ImportError("Medusa package is not available. Cannot run in live mode.")
        graph_path = Path(__file__).parent / "tasks" / self.metadata["graph_layout"]
        defaults_path = "tasks.config.default_settings"  # GraphDefaults.json expected alongside graph
        self.medusa = Medusa(
            graph_layout=graph_path,
            defaults_dir=defaults_path,
            logger=self.logger,
        )
        self.logger.info("Medusa hardware initialised.")

    def _init_medusa_sim(self) -> None:
        """
        Instantiate Medusa against the simulation environment.
        Registers all supported simulators (pumps, valves, hotplates, etc.) via the
        'all_supported' profile, then builds a simulated Medusa from the graph file
        specified in the experiment metadata.
        """
        if not MEDUSA_SIM_AVAILABLE:
            raise ImportError(
                "medusa.sim is not available. Cannot run in simulation mode. "
                "Ensure the Medusa package includes simulation support."
            )
        graph_path = Path(__file__).parent / "tasks" / self.metadata["graph_layout"]
        self.logger.info(f"[SIM] Building simulation environment (profile=all_supported) for graph: {graph_path}")
        self._sim_env = build_sim_environment(profile="all_supported")
        self.medusa = self._sim_env.build_medusa(str(graph_path), defaults_dir="tasks.config.default_settings")
        self.logger.info("[SIM] Medusa simulation environment initialised.")

    # ------------------------------------------------------------------
    # Stage scheduling
    # ------------------------------------------------------------------
    def _wait_for_stage(self, stage: ExperimentStage, t0: float) -> None:
        """
        Block until the stage's scheduled time.
        In dry-run or sim mode, skip sleep.
        Logs a warning if the stage is already overdue.
        Args:
            stage: The stage to wait for.
            t0: Experiment start time as a Unix timestamp.
        """
        target = t0 + stage.offset_seconds
        now = time.time()
        remaining = target - now
        skip_sleep = self.dry_run or self.sim
        if remaining > 0:
            if not skip_sleep:
                wake = datetime.fromtimestamp(target).strftime("%Y-%m-%d %H:%M:%S")
                self.logger.info(
                    f"Waiting {timedelta(seconds=int(remaining))} for stage '{stage.name}' "
                    f"(scheduled at {wake})."
                )
                # Sleep in short intervals to allow future interrupt hook
                while time.time() < target:
                    time.sleep(min(30, target - time.time()))
            else:
                mode_tag = "[SIM]" if self.sim else "[DRY RUN]"
                self.logger.info(
                    f"{mode_tag} Would wait {timedelta(seconds=int(remaining))} for stage '{stage.name}'."
                )
        else:
            overdue = timedelta(seconds=int(-remaining))
            msg = (
                f"Stage '{stage.name}' is {overdue} overdue — starting immediately. "
                "Previous stage likely ran long."
            )
            if overdue > timedelta(seconds=0): # Only notify if actually overdue, not just *exactly* on time
                self.logger.warning(msg)
                slack_alert(f"⚠️ MEDUSA WARNING: {msg}", self.logger)

    # ------------------------------------------------------------------
    # Pre-compilation pass (resolve YAML → flat action dicts, no hardware)
    # ------------------------------------------------------------------
    def _compile_execute_treatment(self, stage_name: str) -> List[Dict]:
        """Resolve execute_treatment into per-vial transfer dicts without issuing hardware calls."""
        compiled = []
        active = [t for t in self.treatments if t.participates_in(stage_name)]
        if not active:
            self.logger.info(f"No treatments active at stage '{stage_name}'.")
            return compiled
        max_replicates = max(len(t.vials) for t in active)
        if self._transfer_order == "replicate":
            pairs = [(t, i) for i in range(max_replicates) for t in active if i < len(t.vials)]
        elif self._transfer_order == "treatment":
            pairs = [(t, i) for t in active for i in range(len(t.vials))]
        elif self._transfer_order == "random":
            pairs = [(t, i) for t in active for i in range(len(t.vials))]
            self._rng.shuffle(pairs)
        else:
            self.logger.warning(f"Unknown transfer_order '{self._transfer_order}'. Falling back to 'replicate'.")
            pairs = [(t, i) for i in range(max_replicates) for t in active if i < len(t.vials)]
        for treatment, idx in pairs:
            vial = treatment.vials[idx]
            params = treatment.stage_params(stage_name)
            transfer_params = {k: params[k] for k in TRANSFER_DEFAULTS}
            compiled.append({
                "action": "transfer",
                "treatment": treatment.name,
                "source": params["source"],
                "destination": vial,
                "volume_mL": params["volume"],
                **transfer_params,
            })
        return compiled

    def _compile_stage_actions(self, stage: "ExperimentStage") -> List[Dict]:
        """Resolve all raw YAML actions for one stage into compiled dicts. No hardware side effects."""
        compiled = []
        for action in stage.actions:
            action_type = action.get("action")
            if action_type == "execute_treatment":
                compiled.extend(self._compile_execute_treatment(stage.name))
            elif action_type == "heat_stir":
                compiled.append({
                    "action": "heat_stir",
                    "hotplate": action["hotplate"],
                    "temp": int(action["temp"]),
                    "rpm": int(action["rpm"]),
                })
            elif action_type == "transfer":
                transfer_params = {k: action.get(k, self._global_defaults[k]) for k in TRANSFER_DEFAULTS}
                compiled.append({
                    "action": "transfer",
                    "source": action["source"],
                    "destination": action["destination"],
                    "volume_mL": float(action["volume_mL"]),
                    **transfer_params,
                })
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
                    "vacuum_time": float(action["vacuum_time"]) if "vacuum_time" in action else None,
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
                compiled.append({
                    "action": "gas_connection",
                    "vessel": action["vessel"],
                    "refill": bool(action.get("refill", False)),
                    "vacuum": bool(action.get("vacuum", False)),
                })
            elif action_type == "delay":
                compiled.append({"action": "delay", "duration": str(action["duration"])})
            else:
                self.logger.warning(f"Unknown action type: '{action_type}'. Skipping.")
        return compiled

    def _compile_all_stages(self) -> None:
        """
        Pre-compile every stage into resolved action dicts and store the flat plan.
        Called once at experiment start before any hardware interaction.
        Populates self._compiled_stages, self._plan, and self._total_steps.
        """
        self._compiled_stages = []
        self._plan = []
        for stage in self.stages:
            actions = self._compile_stage_actions(stage)
            self._compiled_stages.append({
                "stage": stage.name,
                "at": self._seconds_to_duration_str(stage.offset_seconds),
                "actions": actions,
            })
            self._plan.extend(actions)
        self._total_steps = len(self._plan)

    # ------------------------------------------------------------------
    # Stage execution
    # ------------------------------------------------------------------
    def _run_stage(self, stage: ExperimentStage) -> None:
        """Execute pre-compiled actions for one stage, logging step progress."""
        mode_tag = "[SIM] " if self.sim else "[DRY RUN] " if self.dry_run else ""
        self.logger.info(f"{mode_tag}--- BEGIN stage '{stage.name}' ---")
        stage_entry = next(s for s in self._compiled_stages if s["stage"] == stage.name)
        for compiled in stage_entry["actions"]:
            self._current_step += 1
            desc = self._action_description(compiled)
            if self._step_filter is not None and self._current_step not in self._step_filter:
                self.logger.info(
                    f"{mode_tag}Skipping {desc}, Step {self._current_step}/{self._total_steps}"
                )
                continue
            self.logger.info(
                f"{mode_tag}Executing {desc}, Step {self._current_step}/{self._total_steps}"
            )
            try:
                self._execute_compiled_action(compiled)
            except Exception as e:
                msg = f"Action '{compiled.get('action')}' in stage '{stage.name}' failed: {e}"
                self.logger.error(msg)
                slack_alert(f"🚨 MEDUSA ERROR: {msg}", self.logger)
        self.logger.info(f"{mode_tag}--- END stage '{stage.name}' ---")

    def _action_description(self, compiled: Dict) -> str:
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
        return action_type

    def _execute_compiled_action(self, compiled: Dict) -> None:
        """Dispatch a pre-compiled action dict to the appropriate hardware call."""
        action_type = compiled.get("action")
        mode_tag = "[SIM] " if self.sim else "[DRY RUN] " if self.dry_run else ""

        if action_type == "transfer":
            transfer_params = {k: compiled[k] for k in TRANSFER_DEFAULTS if k in compiled}
            label = (
                f"[treatment={compiled['treatment']}, vial={compiled['destination']}]"
                if "treatment" in compiled else "[one-off]"
            )
            self._execute_transfer(
                source=compiled["source"],
                destination=compiled["destination"],
                volume=compiled["volume_mL"],
                transfer_params=transfer_params,
                label=label,
            )

        elif action_type == "heat_stir":
            self.logger.info(
                f"{mode_tag}heat_stir: hotplate='{compiled['hotplate']}', "
                f"temp={compiled['temp']}°C, rpm={compiled['rpm']}"
            )
            if not self.dry_run:
                # heat_stir in Medusa.py operates on a vessel, not directly on a hotplate.
                # The hotplate lookup is automatic. If the YAML specifies the hotplate node
                # directly, we need to find a connected vessel, or we call the hotplate directly.
                # TODO: Decide whether heat_stir YAML field is a vessel or hotplate name.
                # For now, assume it's a vessel name consistent with Medusa.heat_stir signature.
                assert self.medusa is not None
                self.medusa.heat_stir(
                    vessel=compiled["hotplate"],  # NOTE: rename YAML field to 'vessel' in future
                    temperature=compiled["temp"],
                    rpm=compiled["rpm"],
                )

        elif action_type == "slack_alert":
            self.logger.info(f"{mode_tag}slack_alert: {compiled['message']}")
            if not self.dry_run and not self.sim:
                slack_alert(compiled["message"], self.logger)

        elif action_type == "manual_intervention":
            message = compiled["message"]
            if self.sim:
                self.logger.info(f"[SIM] Skipping manual_intervention: {message}")
            else:
                self.logger.info(f"MANUAL INTERVENTION REQUIRED: {message}")
                if not self.dry_run:
                    print(f"\n{'='*60}")
                    print("  ⚠️  MANUAL INTERVENTION REQUIRED")
                    print(f"  {message}")
                    print(f"{'='*60}")
                    try:
                        input("  Press Enter to continue...")
                    except EOFError:
                        # No interactive stdin (e.g. launched by Flask) — wait for /control/continue
                        print("  Waiting for /control/continue signal...")
                        _req = Path("/tmp/medusa_intervention.json")
                        _ack = Path("/tmp/medusa_intervention.ack")
                        _req.write_text(json.dumps({"message": message}))
                        try:
                            while not _ack.exists():
                                time.sleep(0.5)
                        finally:
                            _req.unlink(missing_ok=True)
                            _ack.unlink(missing_ok=True)
                    self.logger.info("Manual intervention acknowledged. Continuing.")

        elif action_type == "delay":
            duration_str = compiled["duration"]
            seconds = parse_duration(duration_str)
            self.logger.info(f"{mode_tag}delay: {duration_str} ({int(seconds)}s)")
            if not self.dry_run and not self.sim:
                time.sleep(seconds)

        elif action_type == "exchange_atmosphere":
            self.logger.info(
                f"{mode_tag}exchange_atmosphere: vessel={compiled['vessel']}, "
                f"method={compiled['method']}, cycles={compiled['cycles']}, delay={compiled['delay']}s"
            )
            if not self.dry_run:
                assert self.medusa is not None
                self.medusa.atmos_change(
                    vessel=compiled["vessel"],
                    cycles=compiled["cycles"],
                    method=compiled["method"],
                    pump_id=compiled.get("pump_id"),
                    volume=compiled.get("volume_mL"),
                    speed=compiled.get("speed"),
                    delay=compiled["delay"],
                    vacuum_time=compiled.get("vacuum_time"),
                    flush_time=compiled.get("flush_time"),
                )

        elif action_type == "gas_connection":
            self.logger.info(
                f"{mode_tag}gas_connection: vessel={compiled['vessel']}, "
                f"refill={compiled['refill']}, vacuum={compiled['vacuum']}"
            )
            if not self.dry_run:
                assert self.medusa is not None
                self.medusa.gas_connection(
                    vessel=compiled["vessel"],
                    refill=compiled["refill"],
                    vacuum=compiled["vacuum"],
                )

        else:
            self.logger.warning(f"Unknown compiled action type: '{action_type}'. Skipping.")

    def _execute_transfer(
        self,
        source: str,
        destination: str,
        volume: float,
        transfer_params: Dict,
        label: str = "",
    ) -> None:
        """
        Execute a single volumetric transfer, or log it in dry-run/sim mode.
        In sim mode, hardware calls are issued against simulated drivers — this method
        behaves identically to live mode from the interpreter's perspective; the
        simulation layer intercepts at the driver level.
        Flush is handled by passing flush and flush speed to transfer_volumetric.
        Manually controlled flushes.
        Note: flush_volume is used as the flush volume per flush cycle by passing it
        as the volume argument to the internal flush calls within transfer_volumetric.
        The Medusa.transfer_volumetric flush parameter accepts a count; the flush volume
        is the transfer volume itself. For a dedicated flush volume, this would require
        a Medusa extension — currently flush reuses transfer volume.
        Args:
            source: Source vessel node ID.
            destination: Destination vessel node ID.
            volume: Transfer volume in mL.
            transfer_params: Dict of pump/speed/flush settings.
            label: Human-readable label for logging.
        """
        if self.sim:
            mode_tag = "[SIM] "
        elif self.dry_run:
            mode_tag = "[DRY RUN] "
        else:
            mode_tag = ""

        rinse_info = ""
        flush_info = ""

        # Scale transfer volume for calibration if specified in metadata or treatment overrides
        volume = volume * transfer_params.get("transfer_multiplier", 1.0) + transfer_params.get("transfer_offset", 0.0)

        if transfer_params['rinse']:
            rinse_info = f"rinse_volume={transfer_params['rinse_volume']} mL, rinse_speed={transfer_params['rinse_speed']} mL/min, "
        if transfer_params['flush']:
            flush_info = f"flush_volume={transfer_params['flush_volume']} mL, flush_speed={transfer_params['flush_speed']} mL/min"
        self.logger.info(
            f"{mode_tag}Transfer {label}: {volume} mL from '{source}' -> '{destination}' | "
            f"draw_speed={transfer_params['draw_speed']} mL/min, "
            f"dispense_speed={transfer_params['dispense_speed']} mL/min, "
            f"clean_count={transfer_params['clean_count']}, "
            f"rinse={transfer_params['rinse']}, {rinse_info}"
            f"flush={transfer_params['flush']}, {flush_info}"
        )

        # handle optional draw_dispense speed separation
        if not isinstance(transfer_params['rinse_speed'], tuple):
            transfer_params['rinse_speed'] = (transfer_params['rinse_speed'], transfer_params['rinse_speed'])
        if not isinstance(transfer_params['flush_speed'], tuple):
            transfer_params['flush_speed'] = (transfer_params['flush_speed'], transfer_params['flush_speed'])

        # In dry-run mode only, skip all hardware calls. In sim mode, self.medusa is
        # a simulated instance — calls proceed normally and are intercepted by sim drivers.
        if self.dry_run:
            return

        assert self.medusa is not None  # type checker
        transfer_type = "liquid"
        if source == "Gas Reservoir Vessel":
            transfer_type = "gas"
        self.medusa.transfer_volumetric(
            pump_id=transfer_params["pump_id"],
            source=source,
            target=destination,
            volume=volume,
            transfer_type=transfer_type,
            draw_speed=transfer_params["draw_speed"],
            dispense_speed=transfer_params["dispense_speed"],
            consider_dead_volume=transfer_params.get("consider_dead_volume", False),
            flush=0,       # disable built-in flush; manual flush handled below
            post_rinse=0,
            pre_rinse=0,
        )
        self.logger.info(f"Consider Dead Volume: {transfer_params['consider_dead_volume']} for this transfer ")
        for _ in range(transfer_params['clean_count']):
            if transfer_params['rinse']:
                self.medusa.transfer_volumetric(
                    pump_id=transfer_params["pump_id"],
                    source=transfer_params["rinse_source"],
                    target=destination,
                    volume=transfer_params["rinse_volume"],
                    transfer_type="liquid",
                    draw_speed=transfer_params["rinse_speed"][0],
                    dispense_speed=transfer_params["rinse_speed"][1],
                    flush=0,
                    post_rinse=0,
                    pre_rinse=0,
                )
            if transfer_params["flush"]:
                self.medusa.transfer_volumetric(
                    pump_id=transfer_params["pump_id"],
                    source="Gas Reservoir Vessel",
                    target=destination,
                    volume=transfer_params["flush_volume"],
                    transfer_type="gas",
                    draw_speed=transfer_params["flush_speed"][0],
                    dispense_speed=transfer_params["flush_speed"][1],
                    flush=0,
                    post_rinse=0,
                    pre_rinse=0,
                )

    # ------------------------------------------------------------------
    # Compiled output
    # ------------------------------------------------------------------
    def _write_compiled_to_path(self, path: Path) -> None:
        """Write the pre-compiled stage plan to a YAML file at the given path."""
        output = {
            "metadata": {
                "name": self.metadata.get("name"),
                "compiled_at": datetime.now().isoformat(),
                "source_file": str(self.yaml_path),
                "transfer_order": self._transfer_order,
                "random_seed": self._random_seed,
                "total_steps": self._total_steps,
            },
            "stages": self._compiled_stages,
        }
        with open(path, "w") as f:
            yaml.dump(output, f, default_flow_style=False, sort_keys=False, allow_unicode=True)

    def _write_compiled_output(self) -> None:
        """Write the compiled plan to self.output_path (used when --output is passed)."""
        assert self.output_path is not None
        self._write_compiled_to_path(self.output_path)
        self.logger.info(f"Compiled output written to: {self.output_path}")
    def _eln_upload_file(self, local_path: Path, upload_name: str, headers: Dict, mime_type: str = "text/plain") -> None:
        """POST a single file to the ELN uploads endpoint, named upload_name."""
        url = f"https://eln.ddomlab.org/api/v2/experiments/{self.eln_exp_id}/uploads"
        try:
            with open(local_path, "rb") as f:
                resp = requests.post(
                    url,
                    headers=headers,
                    files={"file": (upload_name, f, mime_type)},
                )
            resp.raise_for_status()
            self.logger.info(f"ELN upload '{upload_name}' successful (HTTP {resp.status_code}).")
        except Exception as e:
            self.logger.error(f"ELN upload '{upload_name}' failed: {e}")

    def _collect_repo_versions(self) -> str:
        """Return a YAML string mapping repo name -> HEAD commit SHA for all known repos."""
        fixed_repos = {
            "MEDUSA": "/home/medusa/MEDUSA",
            "medusa-server": "/home/medusa/medusa-server",
            "medusa-graph-editor": "/home/medusa/medusa-graph-editor",
        }
        matterlab_root = Path("/home/medusa/matterlab")
        matterlab_repos = {}
        if matterlab_root.is_dir():
            for child in sorted(matterlab_root.iterdir()):
                if child.is_dir() and (child / ".git").exists():
                    matterlab_repos[f"matterlab/{child.name}"] = str(child)

        versions: Dict[str, str] = {}
        for name, path in {**fixed_repos, **matterlab_repos}.items():
            try:
                result = subprocess.run(
                    ["/usr/bin/git", "-C", path, "rev-parse", "HEAD"],
                    capture_output=True, text=True, timeout=10,
                )
                versions[name] = result.stdout.strip() if result.returncode == 0 else f"ERROR: {result.stderr.strip()}"
            except Exception as e:
                versions[name] = f"ERROR: {e}"

        return yaml.dump(versions, default_flow_style=False, sort_keys=False, allow_unicode=True)

    def _load_eln_api_key(self) -> Optional[str]:
        """Load the ELN API key from apikey.yaml, falling back to the ELN_API_KEY env var."""
        apikey_path = Path(__file__).parent / "tasks" / "config" / "apikey.yaml"
        if apikey_path.exists():
            try:
                key = yaml.safe_load(apikey_path.read_text()).get("ELN_API_KEY")
                if key:
                    return key
            except Exception as e:
                self.logger.warning(f"Could not read {apikey_path}: {e}")
        return os.getenv("ELN_API_KEY") or None

    def _eln_upload_start(self) -> None:
        """Upload instructions.yaml and versions.yaml at experiment start."""
        key = self._load_eln_api_key()
        if not key:
            self.logger.warning("ELN API key not found. Skipping start uploads.")
            return
        headers = {"Authorization": f"{key}"}
        self.logger.info(f"ELN start upload to experiment {self.eln_exp_id}...")
        self._eln_upload_file(self.yaml_path, "instructions.yaml", headers)
        versions_path = Path("/tmp/medusa_versions.yaml")
        try:
            versions_path.write_text(self._collect_repo_versions())
            self._eln_upload_file(versions_path, "versions.yaml", headers)
        finally:
            versions_path.unlink(missing_ok=True)

        graph_layout = self.metadata.get("graph_layout")
        if not graph_layout:
            self.logger.warning("No 'graph_layout' in metadata. Skipping graph upload.")
        else:
            graph_path = Path(__file__).parent / "tasks" / graph_layout
            if not graph_path.exists():
                self.logger.warning(f"Graph layout file not found: {graph_path}. Skipping graph upload.")
            else:
                self._eln_upload_file(graph_path, "graph.json", headers, mime_type="application/json")

    def _eln_upload_end(self) -> None:
        """Upload compiled.yaml after all stages complete."""
        key = self._load_eln_api_key()
        if not key:
            self.logger.warning("ELN API key not found. Skipping compiled upload.")
            return
        headers = {"Authorization": f"{key}"}
        temp_path = None
        if self.output_path is None:
            temp_path = Path("/tmp/medusa_compiled_upload.yaml")
            self.output_path = temp_path
            self._write_compiled_output()
        self.logger.info(f"ELN end upload to experiment {self.eln_exp_id}...")
        self._eln_upload_file(self.output_path, "compiled.yaml", headers)
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
            self.output_path = None
        self._log_pth(start=self._start_time, end=datetime.now())

    def _get_pth(self, start: datetime, end: datetime) -> dict:
        """Fetch pressure/temperature/humidity readings with time in [start, end], inclusive."""
        response = requests.get(
            url="https://eln.ddomlab.org:5000/pth/api/range",
            params={"start": start.isoformat(), "end": end.isoformat()},
        )
        response.raise_for_status()
        return response.json()

    def _pth_stats(self, readings: List[dict]) -> Dict[str, Dict[str, Optional[float]]]:
        """Compute mean and standard deviation for the pressure/temperature/humidity channels across a list of pth readings."""
        samples: Dict[str, List[float]] = {"pressure": [], "temperature": [], "humidity": []}
        for reading in readings:
            for key, value in reading.items():
                if not isinstance(value, (int, float)):
                    continue
                key_lower = key.lower()
                for category in samples:
                    if category in key_lower:
                        samples[category].append(value)
                        break
        stats: Dict[str, Dict[str, Optional[float]]] = {}
        for category, values in samples.items():
            stats[category] = {
                "mean": sum(values) / len(values) if values else None,
                "stdev": statistics.stdev(values) if len(values) >= 2 else None,
            }
        return stats

    def _eln_patch_extra_fields(self, extra_fields: Dict[str, Dict], headers: Dict) -> None:
        """Merge the given fields into the experiment's metadata.extra_fields via the ELN API."""
        url = f"https://eln.ddomlab.org/api/v2/experiments/{self.eln_exp_id}"
        try:
            resp = requests.get(url, headers=headers)
            resp.raise_for_status()
            raw_metadata = resp.json().get("metadata")
            metadata = json.loads(raw_metadata) if raw_metadata else {}
            metadata.setdefault("extra_fields", {}).update(extra_fields)
            resp = requests.patch(url, headers=headers, json={"metadata": json.dumps(metadata)})
            resp.raise_for_status()
            self.logger.info("ELN pth metadata update successful.")
        except Exception as e:
            self.logger.error(f"ELN pth metadata update failed: {e}")

    def _log_pth(self, start: datetime, end: datetime) -> None:
        """Fetch pth readings for the experiment window, upload the raw data, and post stats/links as ELN extra_fields."""
        key = self._load_eln_api_key()
        if not key:
            self.logger.warning("ELN API key not found. Skipping pth metadata update.")
            return
        try:
            readings = self._get_pth(start=start, end=end)
        except Exception as e:
            self.logger.error(f"Failed to fetch pth readings: {e}")
            return

        headers = {"Authorization": f"{key}"}
        pth_path = Path("/tmp/medusa_pth.json")
        try:
            pth_path.write_text(json.dumps(readings, indent=2))
            self._eln_upload_file(pth_path, "pth.json", headers, mime_type="application/json")
        finally:
            pth_path.unlink(missing_ok=True)

        stats = self._pth_stats(readings)

        def fmt(value: Optional[float]) -> str:
            return "" if value is None else f"{value:.2f}"

        query = urlencode({"start": start.isoformat(), "end": end.isoformat()})
        extra_fields = {
            "Start Time": {"type": "datetime-local", "value": start.strftime("%Y-%m-%dT%H:%M"), "position": 1},
            "End Time": {"type": "datetime-local", "value": end.strftime("%Y-%m-%dT%H:%M"), "position": 2},
            "Average Pressure": {"type": "number", "unit": "Pa", "units": ["Pa"], "value": fmt(stats["pressure"]["mean"]), "position": 3},
            "Pressure Std Dev": {"type": "number", "unit": "Pa", "units": ["Pa"], "value": fmt(stats["pressure"]["stdev"]), "position": 4},
            "Average Temperature": {"type": "number", "unit": "°C", "units": ["°C"], "value": fmt(stats["temperature"]["mean"]), "position": 5},
            "Temperature Std Dev": {"type": "number", "unit": "°C", "units": ["°C"], "value": fmt(stats["temperature"]["stdev"]), "position": 6},
            "Average Humidity": {"type": "number", "unit": "%", "units": ["%"], "value": fmt(stats["humidity"]["mean"]), "position": 7},
            "Humidity Std Dev": {"type": "number", "unit": "%", "units": ["%"], "value": fmt(stats["humidity"]["stdev"]), "position": 8},
            "PTH Dashboard View": {"type": "url", "value": f"https://eln.ddomlab.org:5000/pth/dashboard?{query}", "position": 9},
        }
        self._eln_patch_extra_fields(extra_fields, headers)

    def _write_sim_snapshot(self) -> None:
        """
        Write the simulation event snapshot to a JSON file alongside --output.
        Only called when both --sim and --output are active.

        The snapshot file is named <output_stem>_sim_snapshot.json and placed in
        the same directory as the compiled output YAML.

        TODO: Also write the snapshot when --sim is given without --output, using
        an auto-generated path like sim_snapshot_<timestamp>.json.
        """
        if self._sim_env is None:
            self.logger.warning("[SIM] Snapshot requested but sim environment is not initialised. Skipping.")
            return

        snapshot = self._sim_env.snapshot()
        snapshot_path = self.output_path.parent / f"{self.output_path.stem}_sim_snapshot.json"

        with open(snapshot_path, "w") as f:
            json.dump(snapshot, f, indent=2, default=str)

        self.logger.info(f"[SIM] Simulation snapshot written to: {snapshot_path}")

    # ------------------------------------------------------------------
    # Utility
    # ------------------------------------------------------------------
    @staticmethod
    def _seconds_to_duration_str(seconds: float) -> str:
        """Convert seconds back to a human-readable duration string."""
        seconds = int(seconds)
        h = seconds // 3600
        m = (seconds % 3600) // 60
        s = seconds % 60
        parts = []
        if h:
            parts.append(f"{h}h")
        if m:
            parts.append(f"{m}m")
        if s or not parts:
            parts.append(f"{s}s")
        return "".join(parts)
# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(
        description="MEDUSA YAML experiment interpreter.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python3 experimentrunner.py experiment.yaml
  python3 experimentrunner.py experiment.yaml --dry-run
  python3 experimentrunner.py experiment.yaml --dry-run --output compiled.yaml
  python3 experimentrunner.py experiment.yaml --sim
  python3 experimentrunner.py experiment.yaml --sim --output compiled.yaml
        """,
    )
    parser.add_argument("yaml_file", type=Path, help="Path to experiment YAML file.")

    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--dry-run",
        action="store_true",
        default=False,
        help="Simulate execution without issuing any hardware commands.",
    )
    mode_group.add_argument(
        "--sim",
        action="store_true",
        default=False,
        help=(
            "Run against the Medusa simulation environment. Hardware drivers are "
            "replaced with simulators; timing is not enforced. Requires medusa.sim."
        ),
    )

    parser.add_argument(
        "--yes", "-y",
        action="store_true",
        default=False,
        help="Skip the confirmation prompt and start immediately (live mode only).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        metavar="FILE",
        help=(
            "Write compiled logical-action summary to FILE (YAML format). "
            "When --sim is active, also writes a <FILE>_sim_snapshot.json alongside it."
        ),
    )
    parser.add_argument(
        "--eln-exp-id", "--eln",
        type=int,
        default=None,
        help=("Experiment ID to upload yaml and metadata to ELN. Requires ELN_API_KEY environment variable to be set.")
    )
    parser.add_argument(
        "--steps",
        nargs="+",
        metavar="RANGE",
        default=None,
        help=(
            "Only execute steps in the specified ranges (1-indexed). "
            "Accepts individual steps and inclusive ranges joined by ':'. "
            "Example: --steps 1:5 30:36  or  --steps 3 7 30:36"
        ),
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=None,
        metavar="N",
        help="Random seed for reproducible transfer ordering when transfer_order is 'random'.",
    )
    args = parser.parse_args()

    if not args.yaml_file.exists():
        print(f"Error: file not found: {args.yaml_file}")
        sys.exit(1)

    if args.steps:
        # Syntax check only — open-ended ranges like "3:" resolve after compilation
        try:
            parse_step_ranges(args.steps, total=999999)
        except ValueError as e:
            print(f"Error parsing --steps: {e}")
            sys.exit(1)

    interpreter = MedusaYAMLInterpreter(
        yaml_path=args.yaml_file,
        dry_run=args.dry_run,
        sim=args.sim,
        output_path=args.output,
        yes=args.yes,
        eln_exp_id=args.eln_exp_id,
        step_ranges=args.steps,
        random_seed=args.seed,
    )
    interpreter.run()

if __name__ == "__main__":
    main()