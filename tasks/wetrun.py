import logging
from pathlib import Path
from themachine_pycontrol import Medusa
from themachine_pycontrol import MedusaDesigner
import logging
import time

logger = logging.getLogger("test")
logger.setLevel(logging.DEBUG)
logger.addHandler(logging.StreamHandler())