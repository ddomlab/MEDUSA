from themachine_pycontrol import Medusa
from pathlib import Path

# Configuration
CONFIG_PATH = Path().resolve() / "config" / "10Valve_6BlueValve.json"
VIALS = ["Valve_Vial#1","Valve_Vial#2","Valve_Vial#3","Valve_Vial#4", "Valve_Vial#5","Valve_Vial#6","Valve_Vial#7","Valve_Vial#8","Valve_Vial#9","Valve_Vial#10"]
VIALS_B=["Valve_Blue_Vial#1","Valve_Blue_Vial#2","Valve_Blue_Vial#3","Valve_Blue_Vial#4", "Valve_Blue_Vial#5","Valve_Blue_Vial#6"]

#Dead volume and error

def Blue_valve_calibration(vol):
    return vol *    (1+(0.532901/100))

def Valve_calibration(vol):
    return vol *    (1+(0.512278/100))
DV_Pump2vial_B = 0.3946
DV_Valve2vial_B = 0.2477
DV_Pump2vial = 0.3793
DV_Valve2vial = 0.2637

vol=2.0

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
    if vial == "Valve_Vial#1":
        medusa.transfer_volumetric(
            pump_id="Pump",
            transfer_type="liquid",
            source="rinse_solvent",
            destination=vial,
            volume=Valve_calibration(vol)+DV_Pump2vial,
            draw_speed=0.2,
            dispense_speed=0.2,
            flush = 0
        )
    else:
        medusa.transfer_volumetric(
            pump_id="Pump",
            transfer_type="liquid",
            source="rinse_solvent",
            destination=vial,
            volume=Valve_calibration(vol)+DV_Valve2vial,
            draw_speed=0.2,
            dispense_speed=0.2,
            flush = 0
        )
        print(f"Liquid transfer complete for {vial}")



for vial in VIALS_B:
    if vial == "Valve_Blue_Vial#1":
        medusa.transfer_volumetric(
            pump_id="Pump",
            transfer_type="liquid",
            source="rinse_solvent",
            destination=vial,
            volume=Blue_valve_calibration(vol)+DV_Pump2vial_B,
            draw_speed=0.2,
            dispense_speed=0.2,
            flush = 0
        )
    else:
        medusa.transfer_volumetric(
            pump_id="Pump",
            transfer_type="liquid",
            source="rinse_solvent",
            destination=vial,
            volume=Blue_valve_calibration(vol)+DV_Valve2vial_B,
            draw_speed=0.2,
            dispense_speed=0.2,
            flush = 0
        )
        print(f"Liquid transfer complete for {vial}")
        

print("All vials transfered!")
