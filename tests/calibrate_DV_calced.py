
from medusa import Medusa
from pathlib import Path
import config.slackbot as sb
import random
# Configuration
CONFIG_PATH = Path().resolve() / "config" / "10Valve_6BlueValve.json"
VIALS_0 = [f"Valve_Vial#{i}" for i in range(1, 11)]
random.shuffle(VIALS_0)
VIALS_B = [f"Valve_Blue_Vial#{i}" for i in range(1, 7)]
random.shuffle(VIALS_B)
sb.send_message(f"Valve:\n + {VIALS_0}\nBlue Valve:\n + {VIALS_B}")
VIALS = VIALS_0 + VIALS_B

#Dead volume and error

# def Blue_valve_calibration(vol):
#     return vol *    (1+(0.532901/100))

# def Valve_calibration(vol):
#     return vol *    (1+(0.512278/100))
# DV_Pump2vial_B = 0.3946
# DV_Valve2vial_B = 0.2477
# DV_Pump2vial = 0.3793
# DV_Valve2vial = 0.2637

# vol=0.1

# Initialize Medusa
medusa = Medusa(CONFIG_PATH)
#prime solvent line
medusa.transfer_volumetric(
            pump_id="Pump",
            transfer_type="liquid",
            source="rinse_solvent",
            target="Waste Vessel",
            volume=1.0,
            draw_speed=0.2,
            dispense_speed=0.2,
            flush = 0
        )

volumes = [v for v in [.25, 0.5 , 1.0, 2.0, 2.5] for _ in range(3)]
volumes += [2.5]
for vial, volume in zip(VIALS + VIALS_B, volumes):
    medusa.transfer_volumetric(
        pump_id="Pump",
        transfer_type="liquid",
        source="rinse_solvent",
        target=vial,
        volume=volume,
        draw_speed=0.2,
        dispense_speed=0.2,
        consider_dead_volume=True,
        flush = 0,
        post_rinse=0,
        pre_rinse=0
    )
    print(f"Liquid transfer complete for {vial}")

        

print("All vials transfered!")
