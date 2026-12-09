"""The service modules are flat (run as `python3 main.py`), so put the service directory on sys.path."""

import sys
from pathlib import Path

SERVICE_DIR = str(Path(__file__).resolve().parent.parent)
if SERVICE_DIR not in sys.path:
    sys.path.insert(0, SERVICE_DIR)
