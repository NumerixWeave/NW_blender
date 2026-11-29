#!/usr/bin/env python3
# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Pre-convert simulation output without Blender.

Example:
 python prepare_cache.py results.pvd --output prepared --field stress --association CELL --component 0 --mode volume --resample-vtu --volume-resolution 128 128 128 --memory-mib 1024
 python prepare_cache.py inspect results.pvd

The converter streams one source frame at a time. Run it in an external Python
with numpy and vtk installed, then copy the whole cache folder to Blender.
"""

import runpy
import sys
from pathlib import Path

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in ("inspect", "convert"):
        sys.argv.insert(1, "convert")
    runpy.run_path(
        str(Path(__file__).resolve().parent / "numerixweave_viz" / "worker.py"), run_name="__main__"
    )
