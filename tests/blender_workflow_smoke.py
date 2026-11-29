# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Run from the checkout with Blender in background mode; see README."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

import bpy

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
import numerixweave_viz as addon

with tempfile.TemporaryDirectory() as tmp:
    folder = Path(tmp)
    worker = os.environ["NW_WORKER_PYTHON"]
    # Build synthetic VTK pieces in the external interpreter.
    subprocess.run(
        [
            worker,
            "-B",
            "-c",
            "from test_workflows import slabs; from pathlib import Path; "
            "import sys; slabs(Path(sys.argv[1]))",
            tmp,
        ],
        check=True,
        cwd=root / "tests",
    )
    pvd = folder / "sequence.pvd"
    pvd.write_text(
        '<VTKFile type="Collection"><Collection>'
        + "".join(f'<DataSet timestep="{t}" file="s0.vti"/>' for t in (0, 2, 2.5))
        + "</Collection></VTKFile>"
    )
    addon.register()
    try:
        scene = bpy.context.scene
        s = scene.nwv
        s.source, s.cache, s.python = str(pvd), str(folder / "mesh"), worker
        s.mode, s.field, s.association = "isosurface", "field", "CELL"
        s.dual_iso, s.iso_value, s.second_iso = True, 5, 10
        s.time_zoom, s.time_start, s.time_end, s.time_step = True, "1", "3", ".1"
        s.field_unit = "custom"
        assert bpy.ops.nwv.build() == {"FINISHED"}
        assert bpy.ops.nwv.load_cache() == {"FINISHED"}
        assert bpy.ops.nwv.stage() == {"FINISHED"}
        caption = scene.objects["NW Caption"].data.body
        assert "source declared Pa" in caption and "second iso=10" in caption
        assert s.dual_iso and s.time_zoom and scene.frame_end == 6
        scene.frame_set(5)
        assert "time 2.0;" in s.status
        scene.frame_set(6)
        assert "time 2.5;" in s.status
        s.cache = str(folder / "volume")
        subprocess.run(
            [
                worker,
                str(root / "prepare_pvti.py"),
                str(folder / "slabs.pvti"),
                "--output",
                s.cache,
                "--field",
                "field",
            ],
            check=True,
        )
        assert bpy.ops.nwv.load_cache() == {"FINISHED"}
        assert bpy.ops.nwv.stage() == {"FINISHED"}
        assert s.mode == "volume" and "Pa (VTK)" in scene.objects["NW Caption"].data.body
        scene.cycles.samples = 2
        scene.render.resolution_percentage = 20
        scene.render.filepath = str(folder / "volume.png")
        bpy.ops.render.render(write_still=True)
        assert Path(scene.render.filepath).stat().st_size > 0
        print("PASS dual contours, time zoom, unit provenance and partition volume")
    finally:
        addon.unregister()
