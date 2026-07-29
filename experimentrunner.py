#!/usr/bin/env python3
"""
Backwards-compatible shim for the pre-package layout.

medusa-server's control blueprint (and any scripts) that invoke
`python3 experimentrunner.py experiment.yaml ...` keep working: this shim
pins the working directory to the repo root and dispatches to the
medusa_runner package (using the in-repo src/ copy if the package is not
installed). Prefer `medusa-run` / `python3 -m medusa_runner` for new use;
remove this file once all callers have migrated.
"""

import os
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent
os.environ.setdefault("MEDUSA_WORKDIR", str(_REPO_ROOT))

try:
    from medusa_runner.cli import main
except ImportError:
    sys.path.insert(0, str(_REPO_ROOT / "src"))
    from medusa_runner.cli import main

if __name__ == "__main__":
    main()
