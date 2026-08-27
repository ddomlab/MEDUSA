from themachine_pycontrol import Medusa
from pathlib import Path

# Configuration
CONFIG_PATH = Path().resolve() / "config" / "notmsok.json"
VIALS = ["9055Vial1", "9055Vial2", "9055Vial3", "99Vial1", "99Vial2", "99Vial3"]

# Initialize Medusa
medusa = Medusa(CONFIG_PATH)

# Flush each vial with gas: 2 flushes, 5 mL each, 3 mL/min
for vial in VIALS:
    print(f"Flushing {vial}...")
    for flush_num in range(2):
        medusa.transfer_volumetric(
            pump_id="Pump",
            transfer_type="gas",
            source="Gas Reservoir Vessel",
            destination=vial,
            volume=5.0,
            draw_speed=3.0,
            dispense_speed=3.0
        )
    print(f"  Completed 2 flushes on {vial}")

print("All vials flushed!")