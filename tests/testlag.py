from themachine_pycontrol import Medusa
from pathlib import Path
import logging

# Logging 
logger = logging.getLogger("laglogger")
logger.setLevel(logging.DEBUG)
handler = logging.FileHandler(str(Path(__file__).parent.parent.resolve() / "logs" / "output.log"))
handler.setLevel(logging.DEBUG)
formatter = logging.Formatter("%(asctime)s - %(name)s - %(levelname)s - %(message)s")
handler.setFormatter(formatter)
logger.addHandler(handler) 

# Configuration
CONFIG_PATH = Path(__file__).resolve().parent / "config" / "10Valve_6BlueValve.json"
# Initialize Medusa
medusa = Medusa(CONFIG_PATH, logger=logger)

VIALS = ["Valve_Vial#1", "Valve_Vial#2", "Valve_Blue_Vial#1", "Valve_Blue_Vial#2"]

# Flush each vial with gas: 1 flushes, 2.5 mL each, 3 mL/s
for vial in VIALS:
    logger.info(f"Flushing {vial}...")
    for flush_num in range(1):
        medusa.transfer_volumetric(
            pump_id="Pump",
            transfer_type="gas",
            source="Gas Reservoir Vessel",
            destination=vial,
            volume=2.5,
            draw_speed=.2,
            dispense_speed=.2
        )
    logger.info(f"Completed 1 flushes on {vial}")

logger.info("All vials flushed!")