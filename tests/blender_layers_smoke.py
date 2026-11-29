# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Open the generated test_layers scene and verify saved-time visibility and framing."""

import bpy
from mathutils import Vector

s = bpy.context.scene
assert s.frame_end == 6 and s.render.engine == "CYCLES"
for frame, width, target, count, overlap in [
    (1, 10, (3, 0.5, 0.5), 2, 1),
    (5, 10, (3, 0.5, 0.5), 2, 1),
    (6, 2, (4, 0, 0), 0, 0),
]:
    s.frame_set(frame)
    assert abs(s.camera.data.ortho_scale - width) < 1e-6
    forward = s.camera.rotation_euler.to_quaternion() @ Vector((0, 0, -1))
    assert (s.camera.location + forward * width * 2 - Vector(target)).length < 1e-4
    outlines = [o for o in s.collection.children["Overlap outline"].objects if not o.hide_render]
    assert len(outlines) == overlap
    for group, expected in [("d_s = A", count), ("d_t = B", 2)]:
        visible = [
            o
            for o in s.collection.children[group].objects
            if not o.hide_render and not o.hide_viewport
        ]
        assert len(visible) == 1 and visible[0]["selected_cells"] == expected
        assert visible[0]["overlap_cells"] == overlap
        mat = visible[0].data.materials[0]
        assert any(n.type == "BSDF_TRANSPARENT" for n in mat.node_tree.nodes)
print("PASS saved camera targets, width, two translucent layers, held time and overlap")
