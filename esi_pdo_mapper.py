#!/usr/bin/env python3
"""ESI -> PDO-mapping JSON. Without arguments: GUI. See --help for the command line."""
import sys

from ecat_tools.cli import mapper_main

if __name__ == "__main__":
    sys.exit(mapper_main())
