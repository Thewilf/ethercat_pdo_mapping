#!/usr/bin/env python3
"""PDO-mapping JSON -> IgH EtherCAT master C project. Without arguments: GUI. See --help."""
import sys

from ecat_tools.cli import codegen_main

if __name__ == "__main__":
    sys.exit(codegen_main())
