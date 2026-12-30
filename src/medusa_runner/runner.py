"""
Experiment orchestration: loads and validates the experiment YAML, compiles
the action plan, schedules stages, and drives the executor and ELN reporter.
"""

import json
import logging
import random
import re
import shutil
import sys
import time
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional

import yaml

from .compiler import ExperimentCompiler, action_description, write_compiled_yaml
from . import graph_history
from .eln import ELNReporter
from .executor import ActionExecutor
from .models import TRANSFER_DEFAULTS, ExperimentStage, Treatment
from .paths import (
    AWAIT_STATE_PATH,
    COMPILED_PLAN_PATH,
    CURRENT_GRAPH_PATH,
    INTERVENTION_ACK_PATH,
    INTERVENTION_REQUEST_PATH,
    LIVE_COMMAND_PATH,
    RUN_LOCK_PATH,
    UPLOAD_PLAN_PATH,
    Workdir,
)
from .run_lock import RunLocked, run_lock
from .utils import parse_step_ranges, setup_logger, slack_alert
from .validation import load_yaml, validate_yaml


class ExperimentRunner:
    """
    Loads, validates, and executes a YAML experiment file against the MEDUSA platform.
    Args:
        yaml_path: Path to the YAML experiment file.
        dry_run: If True, no hardware commands are issued; actions are logged only.
        sim: If True, run against the Medusa simulation environment instead of real hardware.
        output_path: If set, write compiled logical-action summary to this path.
        logger: Optional pre-configured logger.
        yes: Skip the live-mode confirmation prompt.
        eln_exp_id: ELN experiment ID for artifact uploads.
        step_ranges: Raw --steps range strings; resolved after compilation.
        random_seed: Seed for reproducible 'random' transfer ordering.
        workdir: Working directory holding logs/, config/, graphs/, programs/.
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
        workdir: Optional[Workdir] = None,
        graph_override: Optional[str] = None,
    ):
        self.yaml_path = yaml_path
        self.dry_run = dry_run
        self.sim = sim
        self.output_path = output_path
        self.yes = yes
        self.eln_exp_id = eln_exp_id
        self.workdir = workdir or Workdir()
        self.workdir.ensure_on_sys_path()
        self._step_ranges = step_ranges  # raw range strings; resolved to a set after compilation
        self._step_filter: Optional[set] = None
        self._random_seed = random_seed
        self._rng = random.Random(random_seed)  # isolated RNG — doesn't affect global random state
        self.cfg = load_yaml(yaml_path)
        if "experiment" not in self.cfg and "stages" in self.cfg:
            # Compiled-plan replay: compiled output uses a top-level 'stages' key and
            # carries no treatments (transfers are already fully resolved).
            self.cfg["experiment"] = self.cfg.pop("stages")
            self.cfg.setdefault("treatments", [])
        self.metadata = self.cfg.get("metadata", {})
        if graph_override is not None:
            self.metadata["graph_layout"] = graph_override
        # If no log file is specified, create a default one based on the experiment name and current time.
        log_file = self.metadata.get("log_file") or (
            re.sub(r"[^\w\-]", "_", self.metadata.get("name", "experiment"))
            + datetime.now().strftime("_%y-%m-%d-%H:%M")
            + ".log"
        )
        self.logger = logger or setup_logger(log_file, log_dir=self.workdir.logs, name=f"MedusaYAML.{Path(log_file).stem}" if log_file else 'MedusaYAML')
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
            Treatment(t, self._global_defaults) for t in self.cfg.get("treatments", [])
        ]
        self._transfer_order: str = self.metadata.get("transfer_order", "replicate")
        self.executor = ActionExecutor(logger=self.logger, dry_run=dry_run, sim=sim)
        self.eln: Optional[ELNReporter] = (
            ELNReporter(eln_exp_id, self.workdir, self.logger) if eln_exp_id is not None else None
        )
        # Compiled plan — populated at experiment start before any execution
        self._compiled_stages: List[Dict] = []
        self._compiler: Optional[ExperimentCompiler] = None
        self._current_step: int = 0
        # Result of the last-used-graph comparison, filled in at run start
        self._graph_check: Optional[Dict] = None
        self._total_steps: int = 0

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------
    def run(self) -> None:
        """
        Execute the experiment. Blocks until all stages are complete.
        In dry-run mode, simulates timing without sleeping.
        In sim mode, runs against the Medusa simulation environment.
        Exits if another run is in progress: every mode uses the same shared files.
        """
        try:
            with run_lock(RUN_LOCK_PATH):
                self._run()
        except RunLocked as e:
            self.logger.error(f"Not started: {e}.")
            sys.exit(1)

    def _run(self) -> None:
        mode_tag = self.executor.mode_tag
        self.logger.info(f"{mode_tag}Loading experiment: {self.metadata.get('name', self.yaml_path.name)}")

        graph_path = self._graph_path()
        self._graph_check = graph_history.check(
            self.workdir.config,
            self.yaml_path.name,
            self.metadata.get("graph_layout"),
            graph_path,
        )
        if self._graph_check["changed"]:
            self.logger.warning(f"GRAPH CHANGED: {graph_history.describe(self._graph_check)}")
        else:
            self.logger.info(graph_history.describe(self._graph_check))

        if self.sim:
            self.executor.init_sim(graph_path)
        elif not self.dry_run:
            self._confirm_start()
            self.executor.init_live(graph_path)
            # Remember the graph the device is now connected with, so the next
            # run (of any program) can warn if it changed. Recorded as soon as
            # hardware connects, so a run stopped during ELN upload or compiling
            # still counts. Only live runs are recorded — a dry-run or sim
            # against a scratch graph must not overwrite what the machine uses.
            graph_history.record(
                self.workdir.config,
                self.yaml_path.name,
                self.metadata.get("graph_layout"),
                graph_path,
            )

        if self.eln is not None:
            self.eln.upload_start(self.yaml_path, graph_path)

        # Clear any stale flag files from a previously stopped experiment
        INTERVENTION_REQUEST_PATH.unlink(missing_ok=True)
        INTERVENTION_ACK_PATH.unlink(missing_ok=True)
        AWAIT_STATE_PATH.unlink(missing_ok=True)

        # Pre-compile the full action plan and write it to a known location for the web monitor
        self._compile_all_stages()
        if self._step_ranges:
            self._step_filter = parse_step_ranges(self._step_ranges, total=self._total_steps)
        self._write_compiled_to_path(COMPILED_PLAN_PATH)
        self.logger.info(
            f"Compiled plan written to {COMPILED_PLAN_PATH} "
            f"({self._total_steps} total steps across {len(self.stages)} stages)"
        )
        if self._step_filter is not None:
            active_count = sum(1 for i in range(1, self._total_steps + 1) if i in self._step_filter)
            skipped_count = self._total_steps - active_count
            self.logger.info(
                f"Step filter active: {active_count} steps will execute, {skipped_count} will be skipped"
            )

        # Copy the graph layout file so the web monitor always has the current graph
        if graph_path is not None:
            if graph_path.exists():
                shutil.copy2(graph_path, CURRENT_GRAPH_PATH)
                self.logger.info(f"Graph layout copied to {CURRENT_GRAPH_PATH}")
            else:
                self.logger.warning(f"Graph layout file not found: {graph_path}")

        t0 = time.time()
        self.logger.info(f"{mode_tag}Experiment start time: {datetime.now().isoformat()}")

        # _compiled_stages is built in self.stages order, so pair them positionally
        # rather than by name — names are validated unique, but the index is exact.
        for stage, stage_entry in zip(self.stages, self._compiled_stages):
            self._wait_for_stage(stage, t0)
            self._run_stage(stage, stage_entry)

        self.logger.info(f"{mode_tag}All stages complete.")

        if self.output_path:
            self._write_compiled_output()
            if self.sim:
                self._write_sim_snapshot()
        if self.eln is not None:
            self._eln_upload_end()

    # ------------------------------------------------------------------
    # Initialisation helpers
    # ------------------------------------------------------------------
    def _graph_path(self) -> Optional[Path]:
        """Resolve the metadata graph_layout to a file in the workdir's graphs/ directory."""
        graph_layout = self.metadata.get("graph_layout")
        if not graph_layout:
            return None
        return self.workdir.graph_path(graph_layout)

    def _confirm_start(self) -> None:
        """Prompt the user to confirm experiment metadata before live execution."""
        print("\n" + "=" * 60)
        print("  MEDUSA EXPERIMENT — LIVE MODE")
        print("=" * 60)
        print(f"  Name        : {self.metadata.get('name', 'N/A')}")
        print(f"  Graph layout: {self.metadata.get('graph_layout', 'N/A')}")
        if self._graph_check and self._graph_check["changed"]:
            print("-" * 60)
            print("  !! GRAPH WARNING")
            print(f"  {graph_history.describe(self._graph_check)}")
        print(f"  Log file    : {self.metadata.get('log_file', 'N/A')}")
        print(f"  Stages      : {len(self.stages)}")
        print(f"  Treatments  : {len(self.treatments)}")
        print(f"  Transfer order: {self._transfer_order}")
        print("=" * 60)
        if self.yes:
            print("  --yes flag set, skipping confirmation.")
            return
        resp = input("  Start experiment? [yes/no]: ").strip().lower()
        if resp not in ("yes", "y"):
            print("Aborted by user.")
            sys.exit(0)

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
            if overdue > timedelta(seconds=0):  # Only notify if actually overdue, not just *exactly* on time
                self.logger.warning(msg)
                slack_alert(f"⚠️ MEDUSA WARNING: {msg}", self.logger)

    # ------------------------------------------------------------------
    # Compilation and execution
    # ------------------------------------------------------------------
    def _compile_all_stages(self) -> None:
        """
        Pre-compile every stage into resolved action dicts.
        Called once at experiment start before any hardware interaction.
        Populates self._compiled_stages and self._total_steps.
        """
        self._compiler = ExperimentCompiler(
            stages=self.stages,
            treatments=self.treatments,
            global_defaults=self._global_defaults,
            transfer_order=self._transfer_order,
            rng=self._rng,
            logger=self.logger,
        )
        self._compiled_stages = self._compiler.compile()
        self._total_steps = sum(len(s["actions"]) for s in self._compiled_stages)

    def _run_stage(self, stage: ExperimentStage, stage_entry: Dict) -> None:
        """Execute pre-compiled actions for one stage, logging step progress.

        stage_entry is the compiled plan entry for this stage, passed in by
        position so duplicate stage names cannot alias the wrong entry.
        """
        mode_tag = self.executor.mode_tag
        self.logger.info(f"{mode_tag}--- BEGIN stage '{stage.name}' ---")
        # Iterate a copy: a completed await_command session splices its received
        # actions into stage_entry["actions"] in place.
        for compiled in list(stage_entry["actions"]):
            self._current_step += 1
            desc = action_description(compiled)
            if self._step_filter is not None and self._current_step not in self._step_filter:
                self.logger.info(f"{mode_tag}Skipping {desc}, Step {self._current_step}/{self._total_steps}")
                continue
            self.logger.info(f"{mode_tag}Executing {desc}, Step {self._current_step}/{self._total_steps}")
            if compiled.get("action") in ("await_command", "exit_await_command"):
                self._handle_await_action(stage, stage_entry, compiled)
                continue
            try:
                self.executor.execute(compiled)
            except Exception as e:
                msg = f"Action '{compiled.get('action')}' in stage '{stage.name}' failed: {e}"
                self.logger.error(msg)
                slack_alert(f"🚨 MEDUSA ERROR: {msg}", self.logger)
        self.logger.info(f"{mode_tag}--- END stage '{stage.name}' ---")

    # ------------------------------------------------------------------
    # Live command loop (await_command / exit_await_command)
    # ------------------------------------------------------------------
    def _handle_await_action(self, stage: ExperimentStage, stage_entry: Dict, compiled: Dict) -> None:
        """Dispatch await_command/exit_await_command, which are handled by the runner (not the executor)."""
        mode_tag = self.executor.mode_tag
        if compiled["action"] == "exit_await_command":
            # Only meaningful inside a live command loop, where it is consumed
            # directly from the command file — here it is a no-op.
            self.logger.info(f"{mode_tag}exit_await_command outside an await_command loop — skipping.")
            return
        if compiled.get("dummy"):
            self.logger.info(f"{mode_tag}Replayed await_command session marker — not entering command loop.")
            return
        if self.dry_run:
            self.logger.info("[DRY RUN] Would enter await_command loop.")
            return
        self._await_commands(stage, stage_entry, compiled)

    def _read_command_file(self, path: Path) -> Optional[List]:
        """Parse the live-command file. Returns None while the file is absent or mid-write."""
        if not path.exists():
            return None
        try:
            entries = yaml.safe_load(path.read_text())
        except yaml.YAMLError:
            return None  # likely a partial write; retry next poll
        if entries is None:
            return []
        if not isinstance(entries, list):
            self.logger.warning(f"Command file {path} must contain a YAML list of actions. Ignoring.")
            return None
        return entries

    def _await_commands(self, stage: ExperimentStage, stage_entry: Dict, compiled: Dict) -> None:
        """
        Live-command loop for the await_command action.
        Polls a command file (a YAML list of raw actions) and executes new
        entries as they are appended, until an exit_await_command entry
        arrives. All received actions are then spliced into the compiled plan
        via _record_await_session so the session can be replayed verbatim.
        """
        command_path = Path(compiled.get("command_file", LIVE_COMMAND_PATH))
        poll_interval = float(compiled.get("poll_interval", 2.0))
        mode_tag = self.executor.mode_tag
        # Stale commands from a previous session must not execute
        command_path.unlink(missing_ok=True)
        started_at = datetime.now().isoformat(timespec="seconds")
        AWAIT_STATE_PATH.write_text(
            json.dumps(
                {
                    "awaiting": True,
                    "since": started_at,
                    "command_file": str(command_path),
                }
            )
        )
        self.logger.info(
            f"{mode_tag}await_command: polling {command_path} every {poll_interval}s. "
            "Append actions as a YAML list; append '- action: exit_await_command' to finish."
        )
        received: List[Dict] = []
        consumed = 0
        exited = False
        try:
            while not exited:
                time.sleep(poll_interval)
                entries = self._read_command_file(command_path)
                if entries is None:
                    continue
                if len(entries) < consumed:
                    self.logger.warning(
                        f"Command file shrank ({len(entries)} entries < {consumed} consumed). "
                        "Treating remaining entries as already executed."
                    )
                    consumed = len(entries)
                    continue
                for raw in entries[consumed:]:
                    consumed += 1
                    if not isinstance(raw, dict) or "action" not in raw:
                        self.logger.warning(f"Ignoring malformed command entry: {raw!r}")
                        continue
                    if raw["action"] == "exit_await_command":
                        self.logger.info("exit_await_command received — leaving command loop.")
                        exited = True
                        break
                    if raw["action"] == "await_command":
                        self.logger.warning("Nested await_command received — ignoring.")
                        continue
                    assert self._compiler is not None
                    for cmd in self._compiler.compile_actions([raw], stage.name):
                        cmd["received_at"] = datetime.now().isoformat(timespec="seconds")
                        self.logger.info(f"{mode_tag}Executing live command: {action_description(cmd)}")
                        try:
                            self.executor.execute(cmd)
                        except Exception as e:
                            msg = f"Live command '{cmd.get('action')}' in stage '{stage.name}' failed: {e}"
                            self.logger.error(msg)
                            slack_alert(f"🚨 MEDUSA ERROR: {msg}", self.logger)
                        received.append(cmd)
        finally:
            AWAIT_STATE_PATH.unlink(missing_ok=True)
        command_path.unlink(missing_ok=True)
        self._record_await_session(stage_entry, compiled, received, started_at)

    def _record_await_session(
        self, stage_entry: Dict, compiled: Dict, received: List[Dict], started_at: str
    ) -> None:
        """
        Splice a completed await_command session into the compiled plan.
        The live entry is replaced by a dummy await_command marker, the
        received actions, and a dummy exit_await_command marker, so the
        compiled output replays the session verbatim without re-entering the
        command loop. Step counters (and any active step filter) shift by the
        number of inserted steps so later step numbers stay consistent with
        the updated plan.
        """
        start_marker = {"action": "await_command", "dummy": True, "started_at": started_at}
        end_marker = {
            "action": "exit_await_command",
            "dummy": True,
            "ended_at": datetime.now().isoformat(timespec="seconds"),
        }
        idx = next(i for i, a in enumerate(stage_entry["actions"]) if a is compiled)
        stage_entry["actions"][idx : idx + 1] = [start_marker, *received, end_marker]
        delta = len(received) + 1  # 1 slot -> 2 markers + received actions
        awaited_step = self._current_step
        self._total_steps += delta
        self._current_step += delta
        if self._step_filter is not None:
            self._step_filter = {i if i <= awaited_step else i + delta for i in self._step_filter}
        self._write_compiled_to_path(COMPILED_PLAN_PATH)
        self.logger.info(
            f"await_command session recorded: {len(received)} live action(s) spliced into the "
            f"compiled plan ({self._total_steps} total steps; {COMPILED_PLAN_PATH} updated)."
        )

    # ------------------------------------------------------------------
    # Compiled output
    # ------------------------------------------------------------------
    def _write_compiled_to_path(self, path: Path) -> None:
        """Write the pre-compiled stage plan to a YAML file at the given path."""
        write_compiled_yaml(
            path,
            metadata={
                "name": self.metadata.get("name"),
                "source_file": str(self.yaml_path),
                "graph_layout": self.metadata.get("graph_layout"),
                "transfer_order": self._transfer_order,
                "random_seed": self._random_seed,
                "total_steps": self._total_steps,
            },
            compiled_stages=self._compiled_stages,
        )

    def _write_compiled_output(self) -> None:
        """Write the compiled plan to self.output_path (used when --output is passed)."""
        assert self.output_path is not None
        self._write_compiled_to_path(self.output_path)
        self.logger.info(f"Compiled output written to: {self.output_path}")

    def _eln_upload_end(self) -> None:
        """Upload compiled.yaml (and pth metadata) after all stages complete."""
        assert self.eln is not None
        compiled_path = self.output_path
        temp_path = None
        if compiled_path is None:
            # temp_path = Path("/tmp/medusa_compiled_upload.yaml")
    
            temp_path = Path(UPLOAD_PLAN_PATH)
            self._write_compiled_to_path(temp_path)
            compiled_path = temp_path
        try:
            self.eln.upload_end(compiled_path, start=self._start_time, end=datetime.now())
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)

    def _write_sim_snapshot(self) -> None:
        """
        Write the simulation event snapshot to a JSON file alongside --output.
        Only called when both --sim and --output are active.

        The snapshot file is named <output_stem>_sim_snapshot.json and placed in
        the same directory as the compiled output YAML.

        TODO: Also write the snapshot when --sim is given without --output, using
        an auto-generated path like sim_snapshot_<timestamp>.json.
        """
        snapshot = self.executor.sim_snapshot()
        if snapshot is None:
            self.logger.warning("[SIM] Snapshot requested but sim environment is not initialised. Skipping.")
            return
        snapshot_path = self.output_path.parent / f"{self.output_path.stem}_sim_snapshot.json"
        with open(snapshot_path, "w") as f:
            json.dump(snapshot, f, indent=2, default=str)
        self.logger.info(f"[SIM] Simulation snapshot written to: {snapshot_path}")


# Backwards-compatible alias for the pre-refactor class name.
MedusaYAMLInterpreter = ExperimentRunner
