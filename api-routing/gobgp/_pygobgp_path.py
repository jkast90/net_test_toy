"""Puts PyGoBGP's generated gRPC modules on sys.path.

Imported for its effect, before anything that imports ``pygobgp``; it lives in a
module of its own so the importing file keeps all its imports at the top.
"""

import os
import sys

PYGOBGP_API_PATH = "/usr/local/lib/python3.13/site-packages/pygobgp/api"

if os.path.exists(PYGOBGP_API_PATH) and PYGOBGP_API_PATH not in sys.path:
    sys.path.insert(0, PYGOBGP_API_PATH)
