#!/usr/bin/env python3
import sys

sys.dont_write_bytecode = True
if sys.version_info < (3, 10):
    sys.exit("Pebble requires Python 3.10 or later.")

from pebble_core.cli import main

if __name__ == "__main__":
    sys.exit(main())
