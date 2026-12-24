"""
Medusa Cooldown Script
======================
Waits until the specified cooldown time and then cools the hotplate to room temperature.
"""

import logging
import time
from pathlib import Path
from datetime import datetime
from typing import List
from themachine_pycontrol import Medusa
import config.slackbot as slackbot

# =============================================================================
# CONFIGURATION
# =============================================================================

# Set this to your cooldown time (t=72h from original start)
COOLDOWN_TIME = datetime(2026, 2, 2, 11, 52, 0)  # Sunday, Feb 2, 2026 at 11:52 AM

# Temperature to cool to
ROOM_TEMP = 0  # °C

# All vials in the experiment
ALL_VIALS = [
    "100Vial1", "100Vial2", "100Vial3",
    "50Vial1", "50Vial2", "50Vial3",
    "9010Vial1", "9010Vial2", "9010Vial3",
    "9055Vial1", "9055Vial2", "9055Vial3",
    "99Vial1", "99Vial2", "99Vial3",
]

# Path to machine configuration
CONFIG_PATH = Path().resolve() / "config" / "notmsok.json"

# =============================================================================
# FUNCTIONS
# =============================================================================

def notify(message: str) -> None:
    """Send notification via Slack if available, always log."""
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    full_message = f"[{timestamp}] {message}"
    logger.info(full_message)
    slackbot.send_message(full_message)


def wait_until(target_time: datetime) -> None:
    """Wait until a specific datetime."""
    now = datetime.now()
    if target_time > now:
        wait_seconds = (target_time - now).total_seconds()
        notify(f"Waiting until {target_time.strftime('%Y-%m-%d %H:%M:%S')} ({wait_seconds/3600:.1f} hours)")
        time.sleep(wait_seconds)
    else:
        notify(f"Target time {target_time.strftime('%Y-%m-%d %H:%M:%S')} has already passed")


def cooldown(medusa: Medusa, vials: List[str], temperature: float = 0) -> None:
    """Cool down the hotplate."""
    notify(f"Cooling to {temperature}°C and stopping stirring")
    # Since all vials share one hotplate, just use the first vial
    if vials:
        medusa.heat_stir(vials[0], temperature=temperature, rpm=0)
    notify("Cooldown complete")


# =============================================================================
# MAIN
# =============================================================================

if __name__ == "__main__":
    # Set up logging
    logger = logging.getLogger("medusa_cooldown")
    logger.setLevel(logging.DEBUG)
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
    logger.addHandler(handler)
    
    # Print summary
    print("\n" + "=" * 60)
    print("COOLDOWN SCRIPT")
    print("=" * 60)
    print(f"\nCooldown scheduled for: {COOLDOWN_TIME.strftime('%Y-%m-%d %H:%M:%S')}")
    
    now = datetime.now()
    if COOLDOWN_TIME > now:
        wait_hours = (COOLDOWN_TIME - now).total_seconds() / 3600
        print(f"Current time:           {now.strftime('%Y-%m-%d %H:%M:%S')}")
        print(f"Time until cooldown:    {wait_hours:.1f} hours")
    else:
        print(f"WARNING: Cooldown time is in the past!")
        print(f"Current time:           {now.strftime('%Y-%m-%d %H:%M:%S')}")
    
    print(f"\nWill cool to: {ROOM_TEMP}°C")
    print(f"Stirring:     OFF (0 rpm)")
    print("=" * 60 + "\n")
    
    # Confirm
    response = input("Start cooldown script? (yes/no): ")
    if response.lower() != "yes":
        print("Cancelled.")
        exit(0)
    
    # Initialize Medusa
    try:
        medusa = Medusa(CONFIG_PATH)
        notify("Medusa initialized successfully")
    except Exception as e:
        logger.error(f"Failed to initialize Medusa: {e}")
        exit(1)
    
    # Wait and cooldown
    try:
        div = "=" * 60
        notify(div)
        notify("COOLDOWN SCRIPT STARTED")
        notify(f"Will cool at {COOLDOWN_TIME.strftime('%Y-%m-%d %H:%M:%S')}")
        notify(div)
        
        wait_until(COOLDOWN_TIME)
        
        notify("Initiating cooldown...")
        cooldown(medusa, ALL_VIALS, ROOM_TEMP)
        
        notify("=" * 60)
        notify("COOLDOWN COMPLETED - EXPERIMENT FINISHED")
        notify("=" * 60)
        
    except KeyboardInterrupt:
        notify("Script interrupted by user!")
        # Try to cool down anyway
        try:
            notify("Attempting emergency cooldown...")
            cooldown(medusa, ALL_VIALS, ROOM_TEMP)
        except:
            logger.error("Emergency cooldown failed")
        exit(1)
    except Exception as e:
        logger.error(f"Script failed with error: {e}")
        raise