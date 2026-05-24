import logging
from pathlib import Path
from themachine_pycontrol import Medusa
from themachine_pycontrol import MedusaDesigner
import tasks.config.slackbot as slackbot
import logging
import time
from datetime import datetime

logger = logging.getLogger("test")
logger.setLevel(logging.DEBUG)
logger.addHandler(logging.StreamHandler())
config_path = Path().resolve() / "config"
medusa = Medusa(config_path / "machinetest.json")
# Prime the line
medusa.transfer_volumetric(
    transfer_type="liquid",
    source="INPUT",
    pump_id="Pump",
    destination="Waste Vessel",
    volume=.5,
    draw_speed=3,
    flush=0
)
slackbot.send_message("Input line primed")
# Move 12.6 mL toluene to Vial0
medusa.transfer_volumetric(
    transfer_type="liquid",
    source="INPUT",
    destination="Vial0",
    pump_id="Pump",
    volume= 12.6,
    flush=3
)

medusa.heat_stir("Vial0", temperature=25, rpm=180) # Consider dropping temp to zero if we want no heating at all
slackbot.send_message("Started dissolving polymer in toluene. Heating at 25C and stirring at 180rpm.")
time.sleep(10*60.0) # wait 10 minutes
slackbot.send_message("Priming the line from Vial0")
# Prime the line
medusa.transfer_volumetric(
    transfer_type="liquid",
    source="Vial0",
    pump_id="Pump",
    destination="Waste Vessel",
    volume=.35,
    draw_speed=3,
    flush=1
)

# Add 3.0 mL to each vial 1, 2, 3, 4
for i in range(1,5):
    medusa.transfer_volumetric(
        transfer_type="liquid",
        source="Vial0",
        pump_id="Pump",
        destination=f"Vial{i}",
        volume=3.0,
        flush=3
    )
# send string with time  
medusa.heat_stir("Vial1", temperature=25, rpm=180) # Consider dropping temp to zero if we want no heating at all
slackbot.send_message(f"Completed dispensing polymer solution into Vials 1-4 and began stirring at {datetime.now().strftime("%H:%M:%S")}")
