# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Run under factory-startup Blender with NW_WORKER_PYTHON pointing to the VTK worker."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

import bpy

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
import numerixweave_viz as addon

worker = os.environ["NW_WORKER_PYTHON"]
addon.register()
with tempfile.TemporaryDirectory() as tmp:
    folder = Path(tmp)
    subprocess.run(
        [
            worker,
            "-B",
            "-c",
            "import sys,json; from pathlib import Path; from test_workflows import slabs; "
            "from test_layers import fixture; p=Path(sys.argv[1]); slabs(p); "
            "(p/'regions.json').write_text(json.dumps(fixture(p)))",
            tmp,
        ],
        cwd=root / "tests",
        check=True,
    )
    subprocess.run(
        [
            worker,
            str(root / "prepare_pvti.py"),
            str(folder / "slabs.pvti"),
            "--field",
            "field",
            "--output",
            str(folder / "scalar"),
        ],
        check=True,
    )
    original = bpy.context.scene
    original.nwv.cache = str(folder / "scalar")
    original.nwv.python = "/absent"
    assert bpy.ops.nwv.apply_presentation() == {"FINISHED"}
    scene = bpy.context.scene
    assert original.objects.get("Cube") and not scene.objects.get("Cube") and scene.camera
    assert scene.nwv.mode == "volume" and scene.nwv.ready
    p = scene.nw_presentation
    p.preset = "custom"
    p.direction = "top"
    p.palette = "alternate"
    p.width, p.height, p.exposure = 160, 120, 0.5
    assert bpy.ops.nwv.apply_presentation() == {"FINISHED"}
    assert (
        scene.render.resolution_x == 160
        and scene.view_settings.exposure == 0.5
        and scene.get("nw_gray")
    )
    # Explicit source mapping builds a fresh two-field cache.
    s = scene.nwv
    s.source, p.cache, s.python = str(folder / "series.pvd"), str(folder / "layers"), worker
    p.preset = "layers"
    p.schedule = str(folder / "regions.json")
    p.field_s, p.field_t = "A", "B"
    assert bpy.ops.nwv.prepare_layer_cache() == {"FINISHED"}
    s.python = "/no-worker-needed"
    assert bpy.ops.nwv.apply_presentation() == {"FINISHED"}
    scene = bpy.context.scene
    assert scene["cut_axis"] == "Y"
    assert any(o.get("overlap_cells") == 1 for o in scene.objects)
    assert scene.camera.data.ortho_scale == 10
    scene.frame_set(6)
    assert scene.camera.data.ortho_scale == 2
    for obj in scene.objects:
        if obj.type == "MESH":
            assert all(v.co.y <= scene["cut_coordinate"] + 1e-6 for v in obj.data.vertices)
    count = len(bpy.data.scenes)
    assert bpy.ops.nwv.apply_presentation() == {"FINISHED"} and len(bpy.data.scenes) == count
    p = scene.nw_presentation
    p.preset, p.kind, p.palette, p.direction = "custom", "layers", "alternate", "front"
    p.illumination = 1.5
    p.crop, p.first, p.last = True, 5, 6
    p.width, p.height = 160, 120
    p.folder = str(folder / "png")
    assert not Path(p.folder).exists()
    assert bpy.ops.nwv.apply_presentation() == {"FINISHED"}
    scene = bpy.context.scene
    primary = next(o for o in scene.objects if o.get("selected_cells") is not None)
    assert (
        next(n for n in primary.active_material.node_tree.nodes if n.type == "EMISSION")
        .inputs["Strength"]
        .default_value
        == 1.5
    )
    assert scene.frame_start == 5 and scene.frame_end == 6
    assert scene.render.resolution_x == 160
    assert any("Green:" in o.data.body for o in scene.objects if o.type == "FONT")
    scene.cycles.samples = 2
    scene.cycles.use_denoising = False
    path = folder / "configured.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(path))
    bpy.ops.wm.open_mainfile(filepath=str(path))
    scene = bpy.context.scene
    assert scene.frame_current == 5 and scene.nw_presentation.preset == "custom"
    assert bpy.ops.nwv.presentation_render() == {"FINISHED"}
    assert bpy.ops.nwv.presentation_render(animation=True) == {"FINISHED"}
    pngs = sorted((folder / "png").glob("*.png"))
    assert [p.name for p in pngs] == ["frame-000005.png", "frame-000006.png", "still-000005.png"]
    assert all(p.read_bytes().startswith(b"\x89PNG") for p in pngs)
    before = pngs[0].stat().st_mtime_ns
    try:
        bpy.ops.nwv.presentation_render(animation=True)
    except RuntimeError as exc:
        assert "already exists" in str(exc)
    else:
        raise AssertionError("Expected overwrite refusal")
    assert pngs[0].stat().st_mtime_ns == before
    scene.nw_presentation.replace = True
    assert bpy.ops.nwv.presentation_render(animation=True) == {"FINISHED"}
    assert scene.frame_current == 5
    print(
        "PASS presets, cutaway, mapping, held zoom, custom controls, reopen, PNG and overwrite checks"
    )
addon.unregister()
