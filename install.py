#!/usr/bin/env python3
"""Install a local, reviewed Pebble checkout or extracted release."""

import sys
from pathlib import Path

sys.dont_write_bytecode = True
if sys.version_info < (3, 10):
    sys.exit("Pebble requires Python 3.10 or later.")

sys.path.insert(0, str(Path(__file__).resolve().parent / "skills" / "pebble" / "scripts"))
from pebble_core.distribution import install_main

if __name__ == "__main__":
    sys.exit(install_main())
