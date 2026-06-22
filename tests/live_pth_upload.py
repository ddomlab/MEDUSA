"""
Manual, one-off script that performs a REAL pth -> ELN upload by calling the
actual MedusaYAMLInterpreter._log_pth implementation (not a reimplementation,
not mocked). This will upload pth.json and PATCH metadata.extra_fields on the
live experiment below. Not a test — safe to delete after use.
"""
import logging
from pathlib import Path

import experimentrunner as er

EXP_ID = 55

START = er.datetime(2026, 6, 21, 12, 0)
END = er.datetime(2026, 6, 22, 10, 45)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    instance = er.MedusaYAMLInterpreter.__new__(er.MedusaYAMLInterpreter)
    instance.logger = logging.getLogger("live_pth_upload")
    instance.eln_exp_id = EXP_ID

    print(f"Uploading pth data for experiment {EXP_ID}: {START.isoformat()} -> {END.isoformat()}")
    instance._log_pth(start=START, end=END)


if __name__ == "__main__":
    main()
