# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Use a disposable Blender profile. See docs/developers/testing.md."""

import os
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile

import bpy

archive = Path(sys.argv[sys.argv.index("--") + 1]).resolve(strict=True)
root = Path(__file__).resolve().parents[1]
with ZipFile(archive) as bundle:
    for name in ("LICENSE", "NOTICE.md"):
        assert bundle.read(f"numerixweave_viz/{name}") == (root / name).read_bytes()
profile = Path(os.environ["BLENDER_USER_RESOURCES"]).resolve(strict=True)
install_base = Path(bpy.utils.user_resource("SCRIPTS", create=True)).resolve()
assert install_base.is_relative_to(profile), "Refusing to install in the regular user profile"
assert bpy.ops.preferences.addon_install(filepath=str(archive)) == {"FINISHED"}
assert bpy.ops.preferences.addon_enable(module="numerixweave_viz") == {"FINISHED"}
import numerixweave_viz

assert Path(numerixweave_viz.__file__).resolve().is_relative_to(install_base)
source = root / "docs/assets/examples/two-cells.vti"
with tempfile.TemporaryDirectory() as scratch:
    settings = bpy.context.scene.nwv
    settings.python = os.environ["NW_WORKER_PYTHON"]
    settings.source = str(source)
    settings.cache = scratch
    settings.field, settings.association, settings.component, settings.mode = (
        "level",
        "CELL",
        "0",
        "surface",
    )
    assert bpy.ops.nwv.inspect() == {"FINISHED"}
    assert bpy.ops.nwv.build() == {"FINISHED"}
    assert bpy.ops.nwv.stage() == {"FINISHED"}
    settings.python = str(Path(scratch) / "no-worker")
    assert bpy.ops.nwv.load_cache() == {"FINISHED"}
    assert bpy.ops.nwv.apply_presentation() == {"FINISHED"}
    assert (
        bpy.context.scene.camera and len(bpy.context.scene.objects["NW Result"].data.polygons) > 0
    )
    assert "level" in bpy.context.scene.objects["NW Caption"].data.body
print(
    "PASS: installed ZIP, inspected/converted two-cell fixture, staged and reloaded without worker"
)
