from themachine_pycontrol import Medusa
from pathlib import Path

# Configuration
CONFIG_PATH = Path().resolve() / "config" / "10Valve_6BlueValve.json"
VIALS = ["Valve_Vial#1","Valve_Vial#2","Valve_Vial#3","Valve_Vial#4", "Valve_Vial#5","Valve_Vial#6","Valve_Vial#7","Valve_Vial#8","Valve_Vial#9","Valve_Vial#10",
         "Valve_Blue_Vial#1","Valve_Blue_Vial#2","Valve_Blue_Vial#3","Valve_Blue_Vial#4", "Valve_Blue_Vial#5","Valve_Blue_Vial#6"]

# Initialize Medusa
medusa = Medusa(CONFIG_PATH)

#prime solvent line
medusa.transfer_volumetric(
            pump_id="Pump",
            transfer_type="liquid",
            source="rinse_solvent",
            destination="Waste Vessel",
            volume=1.0,
            draw_speed=0.2,
            dispense_speed=0.2,
            flush = 0
        )


# Transfer to each vial solvent: 1 transfer, 1 mL each, 0.2 mL/min
# Flush each vial with gas: 1 flush, 2.5 mL each, 1 mL/min draw, 0.1 mL/min dispense
for vial in VIALS:
    print(f"Flushing {vial}...")
    for flush_num in range(1):
        medusa.transfer_volumetric(
            pump_id="Pump",
            transfer_type="liquid",
            source="rinse_solvent",
            destination=vial,
            volume=2.5,
            draw_speed=0.2,
            dispense_speed=0.2,
            flush = 0
        )
        medusa.transfer_volumetric(
            pump_id="Pump",
            transfer_type="liquid",
            source="rinse_solvent",
            destination=vial,
            volume=2.5,
            draw_speed=0.2,
            dispense_speed=0.2,
            flush = 0
        )
        medusa.transfer_volumetric(
            pump_id="Pump",
            transfer_type="liquid",
            source="rinse_solvent",
            destination=vial,
            volume=2.5,
            draw_speed=0.2,
            dispense_speed=0.2,
            flush = 0
        )
        print(f"Liquid transfer complete for {vial}")


print("All vials transfered!")
