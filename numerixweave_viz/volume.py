# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Regular-cell volume renderer using a tiled float texture, no OpenVDB required."""

import math

import bpy
import numpy as np


def atlas_layout(dimensions):
    nx, ny, nz = map(int, dimensions)
    tx = math.ceil(math.sqrt(nz))
    ty = math.ceil(nz / tx)
    width, height = nx * tx, ny * ty
    if max(width, height) > 16384 or width * height > 16777216:
        raise ValueError(
            "Volume atlas exceeds preview limit: 16,384 pixels per side or 16,777,216 pixels total. Crop/downsample explicitly upstream."
        )
    return nx, ny, nz, tx, ty, width, height


def make_atlas(values, dimensions, limits, mask=None):
    nx, ny, nz, tx, _ty, width, height = atlas_layout(dimensions)
    a = np.asarray(values).reshape((nx, ny, nz), order="F")
    lo, hi = limits
    # A constant field is either transparent (zero) or opaque according to this explicit rule.
    normalized = np.clip((a - lo) / (hi - lo), 0, 1) if hi > lo else np.zeros_like(a)
    pixels = np.zeros((height, width, 4), np.float32)
    validity = (
        np.ones((nx, ny, nz), np.float32)
        if mask is None
        else np.asarray(mask, dtype=np.float32).reshape((nx, ny, nz), order="F")
    )
    if not np.isin(validity, [0, 1]).all():
        raise ValueError("Volume validity mask must contain only zero and one")
    for z in range(nz):
        x, y = (z % tx) * nx, (z // tx) * ny
        pixels[y : y + ny, x : x + nx, :3] = normalized[:, :, z].T[:, :, None]
        pixels[y : y + ny, x : x + nx, 3] = validity[:, :, z].T
    return pixels


def build(scene, data, manifest, scale):
    dimensions = data["dimensions"]
    nx, ny, nz, tx, _ty, width, height = atlas_layout(dimensions)
    mask = data["mask"] if "mask" in data.files else None
    if manifest.get("mask_required") and mask is None:
        raise ValueError("Resampled volume cache is missing its required validity mask")
    pixels = make_atlas(data["volume"], dimensions, manifest["range"], mask)
    image = bpy.data.images.get("NW Volume Atlas")
    if image and tuple(image.size) != (width, height):
        bpy.data.images.remove(image)
        image = None
    if image is None:
        image = bpy.data.images.new(
            "NW Volume Atlas", width=width, height=height, float_buffer=True
        )
    image.colorspace_settings.name = "Non-Color"
    image.alpha_mode = "CHANNEL_PACKED"
    image.pixels.foreach_set(pixels.ravel())
    image.update()
    image.pack()
    b = data["bounds"] * scale
    vertices = [(x, y, z) for x in b[:2] for y in b[2:4] for z in b[4:6]]
    # Outward facing closed bounding box. No surface shader is attached.
    faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    mesh = bpy.data.meshes.new("NW volume box")
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    obj = scene.objects.get("NW Result")
    if obj is None:
        obj = bpy.data.objects.new("NW Result", mesh)
        scene.collection.objects.link(obj)
    else:
        old = obj.data
        obj.data = mesh
        if old.users == 0:
            bpy.data.meshes.remove(old)
    mat = bpy.data.materials.get("NW Volume") or bpy.data.materials.new("NW Volume")
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    nodes.clear()
    links = mat.node_tree.links

    def mathnode(op, a, b=None):
        n = nodes.new("ShaderNodeMath")
        n.operation = op
        for i, x in enumerate((a, b)):
            if x is None:
                continue
            if isinstance(x, (int, float)):
                n.inputs[i].default_value = x
            else:
                links.new(x, n.inputs[i])
        return n.outputs[0]

    tex = nodes.new("ShaderNodeTexCoord")
    split = nodes.new("ShaderNodeSeparateXYZ")
    links.new(tex.outputs["Generated"], split.inputs[0])
    indices = []
    for axis, n in zip("XYZ", (nx, ny, nz)):
        v = mathnode("FLOOR", mathnode("MULTIPLY", split.outputs[axis], n))
        v = mathnode("MINIMUM", mathnode("MAXIMUM", v, 0), n - 1)
        indices.append(v)
    ix, iy, iz = indices
    u = mathnode(
        "DIVIDE",
        mathnode(
            "ADD", mathnode("ADD", mathnode("MULTIPLY", mathnode("MODULO", iz, tx), nx), ix), 0.5
        ),
        width,
    )
    v = mathnode(
        "DIVIDE",
        mathnode(
            "ADD",
            mathnode(
                "ADD", mathnode("MULTIPLY", mathnode("FLOOR", mathnode("DIVIDE", iz, tx)), ny), iy
            ),
            0.5,
        ),
        height,
    )
    combine = nodes.new("ShaderNodeCombineXYZ")
    links.new(u, combine.inputs[0])
    links.new(v, combine.inputs[1])
    texture = nodes.new("ShaderNodeTexImage")
    texture.image = image
    texture.interpolation = "Closest"
    texture.extension = "EXTEND"
    links.new(combine.outputs[0], texture.inputs["Vector"])
    scalar = texture.outputs["Color"]
    # Grayscale channels equal; RGB->value preserves normalized scalar.
    ramp = nodes.new("ShaderNodeValToRGB")
    links.new(scalar, ramp.inputs[0])
    ramp.color_ramp.interpolation = "LINEAR"
    colors = [(0.05, 0.08, 0.45, 1), (0.05, 0.55, 0.75, 1), (0.45, 0.8, 0.42, 1), (1, 0.9, 0.08, 1)]
    if scene.get("nw_gray"):
        colors = [(v, v, v, 1) for v in (0, 1 / 3, 2 / 3, 1)]
    if "nw_colors" in scene:
        from . import scene_palette

        # A color ramp node holds at most 32 colors.
        colors = [(*rgb, 1) for rgb in scene_palette(np.linspace(0, 1, 32), scene)]
    ramp.color_ramp.elements.remove(ramp.color_ramp.elements[1])
    ramp.color_ramp.elements[0].color = colors[0]
    for i, color in enumerate(colors[1:], 1):
        ramp.color_ramp.elements.new(i / (len(colors) - 1)).color = color
    settings = scene.nwv
    diagonal = float(np.linalg.norm([b[1] - b[0], b[3] - b[2], b[5] - b[4]]))
    cutoff = settings.volume_cutoff
    opacity = mathnode(
        "POWER",
        mathnode(
            "MAXIMUM",
            mathnode("DIVIDE", mathnode("SUBTRACT", scalar, cutoff), max(1 - cutoff, 1e-6)),
            0,
        ),
        settings.volume_gamma,
    )
    opacity = mathnode("MULTIPLY", opacity, texture.outputs["Alpha"])
    density = mathnode("MULTIPLY", opacity, settings.volume_density / max(diagonal, 1e-20))
    volume = nodes.new("ShaderNodeVolumePrincipled")
    volume.inputs["Density"].default_value = 0
    links.new(density, volume.inputs["Density"])
    links.new(ramp.outputs["Color"], volume.inputs["Color"])
    links.new(ramp.outputs["Color"], volume.inputs["Emission Color"])
    links.new(
        mathnode("MULTIPLY", opacity, settings.volume_emission / max(diagonal, 1e-20)),
        volume.inputs["Emission Strength"],
    )
    output = nodes.new("ShaderNodeOutputMaterial")
    links.new(volume.outputs[0], output.inputs["Volume"])
    mesh.materials.append(mat)
    return obj
