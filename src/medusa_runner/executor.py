"""
Action execution: dispatches compiled action dicts to Medusa hardware calls,
in live, simulation, or dry-run mode.
"""

import json
import logging
import time
from pathlib import Path
from typing import Any

from .models import TRANSFER_DEFAULTS
from .paths import (
    DEFAULT_SETTINGS_MODULE,
    INTERVENTION_ACK_PATH,
    INTERVENTION_REQUEST_PATH,
)
from .utils import parse_duration, slack_alert

# ---------------------------------------------------------------------------
# Optional imports — Medusa is only needed for live/sim runs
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


class ActionExecutor:
    """
    Executes pre-compiled action dicts against the MEDUSA platform.
    Args:
        logger: Logger instance.
        dry_run: If True, no hardware commands are issued; actions are logged only.
        sim: If True, run against the Medusa simulation environment.
    """

    def __init__(self, logger: logging.Logger, dry_run: bool = False, sim: bool = False):
        self.logger = logger
        self.dry_run = dry_run
        self.sim = sim
        self.medusa: Any | None = None
        self.sim_env: Any | None = None  # MedusaSimulationEnvironment, held for snapshot()

    @property
    def mode_tag(self) -> str:
        if self.sim:
            return "[SIM] "
        if self.dry_run:
            return "[DRY RUN] "
        return ""

    # ------------------------------------------------------------------
    # Initialisation
    # ------------------------------------------------------------------
    def init_live(self, graph_path: Path) -> None:
        """Instantiate the Medusa hardware object."""
        if Medusa is None:
            raise ImportError("Medusa package is not available. Cannot run in live mode.")
        self.medusa = Medusa(
            graph_layout=graph_path,
            defaults_dir=DEFAULT_SETTINGS_MODULE,
            logger=self.logger,
        )
        self.logger.info("Medusa hardware initialised.")

    def init_sim(self, graph_path: Path) -> None:
        """
        Instantiate Medusa against the simulation environment.
        Registers all supported simulators (pumps, valves, hotplates, etc.) via the
        'all_supported' profile, then builds a simulated Medusa from the graph file.
        """
        if not MEDUSA_SIM_AVAILABLE:
            raise ImportError(
                "medusa.sim is not available. Cannot run in simulation mode. "
                "Ensure the Medusa package includes simulation support."
            )
        self.logger.info(
            f"[SIM] Building simulation environment (profile=all_supported) for graph: {graph_path}"
        )
        self.sim_env = build_sim_environment(profile="all_supported")
        self.medusa = self.sim_env.build_medusa(str(graph_path), defaults_dir=DEFAULT_SETTINGS_MODULE)
        self.logger.info("[SIM] Medusa simulation environment initialised.")

    def sim_snapshot(self) -> dict | None:
        """Return the simulation event snapshot, or None if sim is not initialised."""
        if self.sim_env is None:
            return None
        return self.sim_env.snapshot()

    # ------------------------------------------------------------------
    # Dispatch
    # ------------------------------------------------------------------
    def execute(self, compiled: dict) -> None:
        """Dispatch a pre-compiled action dict to the appropriate hardware call."""
        action_type = compiled.get("action")
        mode_tag = self.mode_tag

        if action_type == "transfer":
            transfer_params = {k: compiled[k] for k in TRANSFER_DEFAULTS if k in compiled}
            label = (
                f"[treatment={compiled['treatment']}, vial={compiled['destination']}]"
                if "treatment" in compiled
                else "[one-off]"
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
            self._manual_intervention(compiled["message"])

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

    # ------------------------------------------------------------------
    # Individual actions
    # ------------------------------------------------------------------
    def _manual_intervention(self, message: str) -> None:
        """Pause for operator acknowledgement, via stdin or the /control/continue flag files."""
        if self.sim:
            self.logger.info(f"[SIM] Skipping manual_intervention: {message}")
            return
        self.logger.info(f"MANUAL INTERVENTION REQUIRED: {message}")
        if self.dry_run:
            return
        print(f"\n{'=' * 60}")
        print("  ⚠️  MANUAL INTERVENTION REQUIRED")
        print(f"  {message}")
        print(f"{'=' * 60}")
        try:
            input("  Press Enter to continue...")
        except EOFError:
            # No interactive stdin (e.g. launched by Flask) — wait for /control/continue
            print("  Waiting for /control/continue signal...")
            INTERVENTION_REQUEST_PATH.write_text(json.dumps({"message": message}))
            try:
                while not INTERVENTION_ACK_PATH.exists():
                    time.sleep(0.5)
            finally:
                INTERVENTION_REQUEST_PATH.unlink(missing_ok=True)
                INTERVENTION_ACK_PATH.unlink(missing_ok=True)
        self.logger.info("Manual intervention acknowledged. Continuing.")

    def _execute_transfer(
        self,
        source: str,
        destination: str,
        volume: float,
        transfer_params: dict,
        label: str = "",
    ) -> None:
        """
        Execute a single volumetric transfer, or log it in dry-run/sim mode.
        In sim mode, hardware calls are issued against simulated drivers — this method
        behaves identically to live mode from the interpreter's perspective; the
        simulation layer intercepts at the driver level.
        Clean count is the number of rinse/flush cycles.
        If the clean_count is greater than 0, the system will perform the specified number of rinse and/or flush cycles.
        Rinse and flush are optional, and if enabled, the rinse/flush volumes (for each cycle) and speeds are specified in transfer_params.
        Args:
            source: Source vessel node ID.
            destination: Destination vessel node ID.
            volume: Transfer volume in mL.
            transfer_params: dict of pump/speed/flush settings.
            label: Human-readable label for logging.
        """
        mode_tag = self.mode_tag
        rinse_info = ""
        flush_info = ""

        # Scale transfer volume for calibration if specified in metadata or treatment overrides
        volume = volume * transfer_params.get("transfer_multiplier", 1.0) + transfer_params.get(
            "transfer_offset", 0.0
        )

        if transfer_params["rinse"]:
            rinse_info = f"rinse_volume={transfer_params['rinse_volume']} mL, rinse_speed={transfer_params['rinse_speed']} mL/min, "
        if transfer_params["flush"]:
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
        if not isinstance(transfer_params["rinse_speed"], tuple):
            transfer_params["rinse_speed"] = (transfer_params["rinse_speed"], transfer_params["rinse_speed"])
        if not isinstance(transfer_params["flush_speed"], tuple):
            transfer_params["flush_speed"] = (
                0.2,
                transfer_params["flush_speed"],
            )  # magic number -- reasonable default for draw speed of gas, leaving for now because it isn't worth making configurable

        # In dry-run mode only, skip all hardware calls. In sim mode, self.medusa is
        # a simulated instance — calls proceed normally and are intercepted by sim drivers.
        if self.dry_run:
            return

        assert self.medusa is not None  # type checker
        if source == "Gas Reservoir Vessel": # Somewhat of a magic number but is enforced by the YAML schema and Medusa graph. If source is the gas reservoir, we are transferring gas.
            transfer_type = "gas"
        else:
            transfer_type = "liquid"
        # The published medusa-sdl does not know this option, so it is only passed when used.
        dead_volume = {"consider_dead_volume": True} if transfer_params.get("consider_dead_volume") else {}
        self.medusa.transfer_volumetric(
            pump_id=transfer_params["pump_id"],
            source=source,
            target=destination,
            volume=volume,
            transfer_type=transfer_type,
            draw_speed=transfer_params["draw_speed"],
            dispense_speed=transfer_params["dispense_speed"],
            **dead_volume,
            flush=0,  # disable built-in flush; manual flush handled below
            post_rinse=0,
            pre_rinse=0,
        )
        self.logger.info(
            f"Consider Dead Volume: {transfer_params['consider_dead_volume']} for this transfer "
        )

        # Perform rinse/flush cycles if specified.
        # Using transfer_volumetric instead of Medusa.rinse/flush to allow for custom draw/dispense speeds and volumes.
        for _ in range(transfer_params["clean_count"]):
            if transfer_params["rinse"]:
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
                    # Somewhat of a "magic value," but is enforced by the YAML schema and Medusa graph. If source is the gas reservoir, we are transferring gas.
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
