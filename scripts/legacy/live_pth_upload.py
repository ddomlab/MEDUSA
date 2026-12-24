"""
Manual, one-off script that performs a REAL pth -> ELN upload by calling the
actual ELNReporter._log_pth implementation (not a reimplementation, not
mocked). This will upload pth.json and PATCH metadata.extra_fields on the
live experiment below. Not a test — safe to delete after use.

Run from the repo root so config/apikey.yaml resolves.
"""

import logging
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from medusa_runner.eln import ELNReporter
from medusa_runner.paths import Workdir

EXP_ID = 55

START = datetime(2026, 6, 21, 12, 0)
END = datetime(2026, 6, 22, 10, 45)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    workdir = Workdir(Path(__file__).resolve().parent.parent)
    reporter = ELNReporter(EXP_ID, workdir, logging.getLogger("live_pth_upload"))

    print(f"Uploading pth data for experiment {EXP_ID}: {START.isoformat()} -> {END.isoformat()}")
    reporter._log_pth(start=START, end=END)


if __name__ == "__main__":
    main()
