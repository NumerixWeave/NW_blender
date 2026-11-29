# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Offline entry point for nodal layer cache preparation."""

import runpy
import sys
from pathlib import Path

worker_dir = Path(__file__).resolve().parent / "numerixweave_viz"
sys.path.insert(0, str(worker_dir))
from layer_worker import prepare  # noqa: E402, F401  (re-exported for callers and tests)

if __name__ == "__main__":
    runpy.run_path(str(worker_dir / "layer_worker.py"), run_name="__main__")
