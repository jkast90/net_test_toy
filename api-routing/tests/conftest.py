"""Test setup for api-routing.

The package is deployed under its hyphenated directory name (PYTHONPATH=/app,
python -m api-routing.unified_bgp_api), so tests import it with
importlib.import_module("api-routing....") from the repo root. The vendored
PyGoBGP library is not installed in the venv: put it on the path here.
"""

import os
import sys
from pathlib import Path

SERVICE_DIR = Path(__file__).resolve().parent.parent

for entry in (str(SERVICE_DIR / "PyGoBGP"), str(Path(__file__).resolve().parent)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

# unified_bgp_api builds its backend managers at import time; none of them is wanted here.
for flag in ("ENABLE_GOBGP", "ENABLE_FRR", "ENABLE_EXABGP"):
    os.environ[flag] = "false"
