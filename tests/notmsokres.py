"""
Medusa Automated Reaction Script - RESUME VERSION
==================================================
Resumes from t=24h after completing 50/50 transfers.

Stock A (0.6 mL) was transferred MANUALLY to each vial at t=0h.
Heating to 80°C was started at t=0h.
"""

import logging
import time
from pathlib import Path
from datetime import datetime, timedelta
from typing import Dict, List, Optional
from themachine_pycontrol import Medusa
import config.slackbot as slackbot

# =============================================================================
# RESUME CONFIGURATION - EDIT THESE!
# =============================================================================

# CRITICAL: Set this to your ORIGINAL experiment start time from yesterday
# Check your logs from ~24 hours ago for the first "EXPERIMENT STARTED" message
ORIGINAL_START_TIME = datetime(2026, 1, 30, 11, 52, 0)  # ← EDIT THIS!

# What we're resuming from
RESUME_CONFIG = {
    "time_point": 24,  # We're at the 24h additions
    "completed_conditions": ["50/50"],  # Already done at t=24h
}

# =============================================================================
# CONFIGURATION - Same as original
# =============================================================================

SIMULATION = False

# Timing parameters (in seconds)
TIMING = {
    "hours_24": 24 * 60 * 60,
    "hours_48": 48 * 60 * 60,
    "hours_72": 72 * 60 * 60,
}

# Temperature settings (in °C)
TEMPERATURES = {
    "reaction": 80,
    "room": 0,
}

# Stirring speed (in rpm)
STIRRING = {
    "rpm": 400,
}

# Transfer settings
TRANSFER = {
    "draw_speed": 1,      # mL/min
    "dispense_speed": 1,  # mL/min
    "flush_count": 3,     # Number of gas flushes after transfer
    "prime_volume": 0.5,  # mL to prime lines
}

# Stock source names
STOCKS = {
    "A": "Stock A",  # Manual transfer - not used in automation
    "B": "Stock B",
}

# Number of replicates per condition
NUM_REPLICATES = 3

# Reaction conditions configuration
REACTION_CONDITIONS = {
    "100": {
        "vials": [f"100Vial{n+1}" for n in range(NUM_REPLICATES)],
        "schedule": [
            (0, 3.0),  # Initial: 3.0 mL Stock B
        ],
    },
    "50/50": {
        "vials": [f"50Vial{n+1}" for n in range(NUM_REPLICATES)],
        "schedule": [
            (0, 1.5),   # Initial: 1.5 mL Stock B
            (24, 1.5),  # After 24h: 1.5 mL Stock B
        ],
    },
    "90/10": {
        "vials": [f"9010Vial{n+1}" for n in range(NUM_REPLICATES)],
        "schedule": [
            (0, 2.7),   # Initial: 2.7 mL Stock B
            (24, 0.3),  # After 24h: 0.3 mL Stock B
        ],
    },
    "90/5/5": {
        "vials": [f"9055Vial{n+1}" for n in range(NUM_REPLICATES)],
        "schedule": [
            (0, 2.7),    # Initial: 2.7 mL Stock B
            (24, 0.15),  # After 24h: 0.15 mL Stock B
            (48, 0.15),  # After 48h: 0.15 mL Stock B
        ],
    },
    "99/1": {
        "vials": [f"99Vial{n+1}" for n in range(NUM_REPLICATES)],
        "schedule": [
            (0, 2.97),   # Initial: 2.97 mL Stock B
            (24, 0.03),  # After 24h: 0.03 mL Stock B
        ],
    },
}

# Dry-run mode
DRY_RUN = False

# Path to machine configuration
CONFIG_PATH = Path().resolve() / "config" / "notmsok.json"


def notify(message: str) -> None:
    """Send notification via Slack if available, always log."""
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    full_message = f"[{timestamp}] {message}"
    logger.info(full_message)
    slackbot.send_message(full_message)


# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

def prime_line(medusa: Medusa, source: str) -> None:
    """Prime the transfer line from a source to waste."""
    notify(f"Priming line from {source}")
    if DRY_RUN:
        notify("  [DRY RUN] Would prime line")
        return
    medusa.transfer_volumetric(
        pump_id="Pump",
        transfer_type="liquid",
        source=source,
        destination="Waste Vessel",
        volume=TRANSFER["prime_volume"],
        draw_speed=TRANSFER["draw_speed"],
        flush=0,
    )


def transfer_to_vial(medusa: Medusa, source: str, vial: str, volume: float) -> None:
    """Transfer liquid from source to a vial."""
    if DRY_RUN:
        notify("  [DRY RUN] Would transfer")
        return
    medusa.transfer_volumetric(
        pump_id="Pump",
        transfer_type="liquid",
        source=source,
        destination=vial,
        volume=volume,
        draw_speed=TRANSFER["draw_speed"],
        dispense_speed=TRANSFER["dispense_speed"],
    )
    for i in range(TRANSFER["flush_count"]):
        medusa.transfer_volumetric(
            pump_id="Pump",
            transfer_type="gas",
            source="Gas Reservoir Vessel",
            destination=vial,
            volume=2.5,
            draw_speed=4,
            dispense_speed=4
        )


def set_heating(medusa: Medusa, vials: List[str], temperature: float, rpm: float = 0) -> None:
    """Set heating and stirring for vials."""
    if vials:
        notify(f"Setting temperature to {temperature}°C (rpm={rpm})")
        if DRY_RUN:
            notify("  [DRY RUN] Would set heating")
            return
        medusa.heat_stir(vials[0], temperature=temperature, rpm=rpm)


def wait_until(target_time: datetime) -> None:
    """Wait until a specific datetime."""
    now = datetime.now()
    if target_time > now:
        wait_seconds = (target_time - now).total_seconds()
        notify(f"Waiting until {target_time.strftime('%Y-%m-%d %H:%M:%S')} ({wait_seconds/3600:.1f} hours)")
        if DRY_RUN:
            notify("  [DRY RUN] Skipping wait")
            return
        time.sleep(wait_seconds)


def get_all_vials() -> List[str]:
    """Get a flat list of all vials from all conditions."""
    all_vials = []
    for condition in REACTION_CONDITIONS.values():
        all_vials.extend(condition["vials"])
    return all_vials


def build_schedule() -> List[Dict]:
    """Build a chronological schedule of all transfers."""
    schedule = []
    for condition_name, config in REACTION_CONDITIONS.items():
        for delay_hours, volume in config["schedule"]:
            schedule.append({
                "delay_hours": delay_hours,
                "condition": condition_name,
                "vials": config["vials"],
                "volume": volume,
            })
    schedule.sort(key=lambda x: x["delay_hours"])
    return schedule


# =============================================================================
# MAIN EXECUTION - RESUME VERSION
# =============================================================================

def run_experiment_resumed(medusa: Medusa) -> None:
    """Execute the experiment protocol starting from resume point."""
    
    experiment_start = ORIGINAL_START_TIME
    current_time = datetime.now()
    elapsed_hours = (current_time - experiment_start).total_seconds() / 3600
    
    div: str = "=" * 60
    notify(div)
    notify("EXPERIMENT RESUMED")
    notify(div)
    notify(f"Original start: {experiment_start.strftime('%Y-%m-%d %H:%M:%S')}")
    notify(f"Current time:   {current_time.strftime('%Y-%m-%d %H:%M:%S')}")
    notify(f"Elapsed:        {elapsed_hours:.1f} hours")
    notify(f"Resume point:   t={RESUME_CONFIG['time_point']}h")
    notify(f"Completed:      {', '.join(RESUME_CONFIG['completed_conditions'])}")
    notify(div)
    
    # Build the transfer schedule
    schedule = build_schedule()
    
    # Group transfers by delay time
    grouped_schedule = {}
    for item in schedule:
        delay = item["delay_hours"]
        if delay not in grouped_schedule:
            grouped_schedule[delay] = []
        grouped_schedule[delay].append(item)
    
    # Re-prime the line before continuing
    notify("Re-priming Stock B line after resume...")
    prime_line(medusa, STOCKS["B"])
    
    # Execute transfers at each time point
    for delay_hours in sorted(grouped_schedule.keys()):
        # Skip time points before resume point
        if delay_hours < RESUME_CONFIG["time_point"]:
            notify(f"[RESUME] Skipping t={delay_hours}h (already completed)")
            continue
        
        transfers = grouped_schedule[delay_hours]
        target_time = experiment_start + timedelta(hours=delay_hours)
        
        # Wait if needed
        if delay_hours > 0:
            current = datetime.now()
            if current < target_time:
                wait_until(target_time)
                # Re-prime after waiting
                prime_line(medusa, STOCKS["B"])
            else:
                notify(f"[RESUME] Already at/past t={delay_hours}h, proceeding immediately")
        
        notify(f"--- Executing transfers at t={delay_hours}h ---")
        
        for transfer in transfers:
            condition = transfer["condition"]
            volume = transfer["volume"]
            
            # Skip completed conditions at the resume time point
            if delay_hours == RESUME_CONFIG["time_point"]:
                if condition in RESUME_CONFIG["completed_conditions"]:
                    notify(f"[RESUME] Skipping {condition} (already completed)")
                    continue
            
            notify(f"Starting {condition} transfers ({volume} mL × {len(transfer['vials'])} vials)")
            
            for vial in transfer["vials"]:
                transfer_to_vial(medusa, STOCKS["B"], vial, volume)
            
            notify(f"Completed {condition} transfers ({volume} mL to each of {len(transfer['vials'])} vials)")
    
    # Wait for 72 hours total from ORIGINAL start
    cooling_time = experiment_start + timedelta(hours=72)
    notify(f"Waiting for t=72h cooling point: {cooling_time.strftime('%Y-%m-%d %H:%M:%S')}")
    wait_until(cooling_time)
    
    # Cool down
    notify("72 hours elapsed - cooling to room temperature")
    all_vials = get_all_vials()
    set_heating(medusa, all_vials, TEMPERATURES["room"], 0)
    
    notify("=" * 60)
    notify("EXPERIMENT COMPLETED")
    notify("=" * 60)


def print_resume_summary() -> None:
    """Print a summary of what will happen."""
    print("\n" + "=" * 60)
    print("RESUME EXPERIMENT SUMMARY")
    print("=" * 60)
    
    print(f"\nOriginal experiment started: {ORIGINAL_START_TIME.strftime('%Y-%m-%d %H:%M:%S')}")
    current = datetime.now()
    elapsed = (current - ORIGINAL_START_TIME).total_seconds() / 3600
    print(f"Current time:                {current.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"Elapsed time:                {elapsed:.1f} hours")
    
    print(f"\nResuming from: t={RESUME_CONFIG['time_point']}h")
    print(f"Already completed at t=24h: {', '.join(RESUME_CONFIG['completed_conditions'])}")
    
    print(f"\nRemaining transfers at t=24h:")
    print(f"  90/10: 0.3 mL to 3 vials")
    print(f"  90/5/5: 0.15 mL to 3 vials")
    print(f"  99/1: 0.03 mL to 3 vials")
    
    print(f"\nScheduled transfers at t=48h:")
    t48 = ORIGINAL_START_TIME + timedelta(hours=48)
    print(f"  Time: {t48.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"  90/5/5: 0.15 mL to 3 vials")
    
    print(f"\nCooldown at t=72h:")
    t72 = ORIGINAL_START_TIME + timedelta(hours=72)
    print(f"  Time: {t72.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"  Cool to {TEMPERATURES['room']}°C, stirring off")
    
    print("=" * 60 + "\n")


# =============================================================================
# ENTRY POINT
# =============================================================================

if __name__ == "__main__":
    # Set up logging
    logger = logging.getLogger("medusa_reaction_resume")
    logger.setLevel(logging.DEBUG)
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
    logger.addHandler(handler)
    
    # Print resume summary
    print_resume_summary()
    
    # Check for dry-run flag
    import sys
    if "--dry-run" in sys.argv:
        DRY_RUN = True
        print("\n*** DRY RUN MODE - No actual transfers will occur ***\n")
    
    # Confirm before starting
    response = input("Resume experiment? (yes/no): ")
    
    if response.lower() != "yes":
        print("Resume cancelled.")
        exit(0)
    
    # Initialize Medusa
    medusa = None
    if not DRY_RUN:
        try:
            medusa = Medusa(CONFIG_PATH)
            notify("Medusa initialized successfully")
        except Exception as e:
            logger.error(f"Failed to initialize Medusa: {e}")
            exit(1)
    else:
        notify("[DRY RUN] Skipping Medusa initialization")
    
    # Run the resumed experiment
    try:
        run_experiment_resumed(medusa)
    except KeyboardInterrupt:
        notify("Experiment interrupted by user!")
        # Safety: try to cool down
        if not DRY_RUN and medusa is not None:
            try:
                all_vials = get_all_vials()
                set_heating(medusa, all_vials, TEMPERATURES["room"], 0)
                notify("Emergency cooldown initiated")
            except:
                pass
        exit(1)
    except Exception as e:
        logger.error(f"Experiment failed with error: {e}")
        raise