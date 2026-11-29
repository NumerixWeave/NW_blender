# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Build an editable Blender scene from prepare_layers.py output; run with --background."""

import json
import tempfile
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector


def material(name, color):
    mat = bpy.data.materials.new(name)
    mat.diffuse_color = (*color, 0.45)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    nodes.clear()
    mix = nodes.new("ShaderNodeMixShader")
    mix.inputs[0].default_value = 0.45
    glass = nodes.new("ShaderNodeBsdfTransparent")
    tint = nodes.new("ShaderNodeEmission")
    tint.inputs["Color"].default_value = (*color, 1)
    links = mat.node_tree.links
    links.new(glass.outputs[0], mix.inputs[1])
    links.new(tint.outputs[0], mix.inputs[2])
    links.new(mix.outputs[0], nodes.new("ShaderNodeOutputMaterial").inputs["Surface"])
    return mat


def visibility(obj, start, stop):
    for frame, hidden in (
        ([(1, True)] if start > 1 else []) + [(start, False)] + ([(stop, True)] if stop else [])
    ):
        obj.hide_viewport = obj.hide_render = hidden
        for prop in ("hide_viewport", "hide_render"):
            obj.keyframe_insert(data_path=prop, frame=frame)


def create_scene(
    cache,
    colors=((1, 0.22, 0.04), (0.08, 0.53, 1)),
    cut_axis=None,
    fraction=0.5,
    labels=("Orange", "Blue"),
):
    meta = json.loads((cache / "layers.json").read_text())
    scene = bpy.data.scenes.new("Saved field layers")
    bpy.context.window.scene = scene
    scene.render.engine = "CYCLES"
    scene.render.resolution_x, scene.render.resolution_y = 960, 720
    scene.render.resolution_percentage = 100
    frames = meta["frames"]
    scene.frame_end = frames[-1]["frame"]
    scene["selection"] = meta["reducer"] + " > 0.75"
    for j, (role, field, color) in enumerate(zip(("d_s", "d_t"), meta["fields"], colors)):
        name = f"{role} = {field}"
        group = bpy.data.collections.new(name)
        scene.collection.children.link(group)
        mat = material(name, color)
        for idx, frame in enumerate(frames):
            path = (cache / frame["file"]).resolve()
            if not path.is_relative_to(cache.resolve()):
                raise ValueError("Layer snapshot outside cache")
            with np.load(path, allow_pickle=False) as arrays:
                mesh = bpy.data.meshes.new(name)
                mesh.from_pydata(arrays[f"points{j}"].tolist(), [], arrays[f"faces{j}"].tolist())
                mesh.update()
            obj = bpy.data.objects.new(f"{name} | time {frame['time']}", mesh)
            group.objects.link(obj)
            mesh.materials.append(mat)
            obj["saved_time"], obj["selected_cells"], obj["overlap_cells"] = (
                frame["time"],
                frame["counts"][j],
                frame["overlap"],
            )
            visibility(
                obj, frame["frame"], frames[idx + 1]["frame"] if idx + 1 < len(frames) else None
            )
    overlap = bpy.data.collections.new("Overlap outline")
    scene.collection.children.link(overlap)
    outline = material("Overlap outline", (0.9, 0.92, 1.0))
    for idx, frame in enumerate(frames):
        if not frame["overlap"]:
            continue
        with np.load(cache / frame["file"], allow_pickle=False) as arrays:
            vertices = arrays["overlap_points"]
            faces = arrays["overlap_faces"]
        mesh = bpy.data.meshes.new("Overlap boundary")
        mesh.from_pydata(vertices.tolist(), [], faces.tolist())
        mesh.update()
        obj = bpy.data.objects.new(f"Overlap | time {frame['time']}", mesh)
        overlap.objects.link(obj)
        mesh.materials.append(outline)
        wire = obj.modifiers.new("Outline", "WIREFRAME")
        edge_lengths = np.linalg.norm(vertices[faces[:, 0]] - vertices[faces[:, 1]], axis=1)
        wire.thickness = float(np.median(edge_lengths)) * 0.018
        visibility(obj, frame["frame"], frames[idx + 1]["frame"] if idx + 1 < len(frames) else None)
    legend = bpy.data.curves.new("Field legend", "FONT")
    legend.body = (
        f"{labels[0]}: d_s = {meta['fields'][0]}   |   {labels[1]}: d_t = {meta['fields'][1]}"
        + "\nCell nodal mean > 0.75   |   White outline: both"
    )
    ink = bpy.data.materials.new("Legend ink")
    ink.use_nodes = True
    nodes = ink.node_tree.nodes
    emission = nodes.new("ShaderNodeEmission")
    ink.node_tree.links.new(emission.outputs[0], nodes.get("Material Output").inputs["Surface"])
    legend.materials.append(ink)
    for idx, region in enumerate(meta["regions"]):
        camera = bpy.data.cameras.new("Region")
        obj = bpy.data.objects.new(f"Region at {region['time']}", camera)
        scene.collection.objects.link(obj)
        width = region["extent"]
        center = Vector(region["center"])
        offset = Vector((1.4, -1.8, 1.3)).normalized() * width * 2
        obj.location = center + offset
        obj.rotation_euler = (-offset).to_track_quat("-Z", "Y").to_euler()
        camera.type, camera.ortho_scale = "ORTHO", width
        camera.clip_start, camera.clip_end = max(width * 0.0001, 0.000001), width * 100
        caption = bpy.data.objects.new("Field legend", legend)
        scene.collection.objects.link(caption)
        caption.parent = obj
        caption.location = (-0.47 * width, -0.30 * width, -width)
        caption.scale = (width * min(0.019, 0.90 / max(len(legend.body.splitlines()[0]), 1)),) * 3
        visibility(
            caption,
            region["frame"],
            meta["regions"][idx + 1]["frame"] if idx + 1 < len(meta["regions"]) else None,
        )
        marker = scene.timeline_markers.new(obj.name, frame=region["frame"])
        marker.camera = obj
        if region["frame"] == 1:
            scene.camera = obj
    scene.frame_set(1)
    if cut_axis is not None:
        cut_layers(scene, cut_axis, fraction)
    return scene


def cut_layers(scene, axis, fraction):
    """Open a single model-space plane through every selected boundary at every time."""
    import bmesh

    objects = [obj for obj in scene.objects if obj.type == "MESH" and len(obj.data.vertices)]
    if not objects:
        return
    low = min(min(p[axis] for p in obj.bound_box) for obj in objects)
    high = max(max(p[axis] for p in obj.bound_box) for obj in objects)
    plane = Vector((0, 0, 0))
    plane[axis] = low + (high - low) * fraction
    normal = Vector((0, 0, 0))
    normal[axis] = 1
    for obj in objects:
        bm = bmesh.new()
        try:
            bm.from_mesh(obj.data)
            geometry = list(bm.verts) + list(bm.edges) + list(bm.faces)
            bmesh.ops.bisect_plane(
                bm, geom=geometry, plane_co=plane, plane_no=normal, dist=0, clear_outer=True
            )
            bm.to_mesh(obj.data)
            obj.data.update()
        finally:
            bm.free()
    scene["cut_axis"] = "XYZ"[axis]
    scene["cut_coordinate"] = plane[axis]


def build(cache, output):
    if output.exists() or output.suffix.lower() != ".blend":
        raise ValueError("Choose a new .blend file")
    create_scene(cache)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        staged = Path(tmp) / output.name
        bpy.ops.wm.save_as_mainfile(filepath=str(staged), copy=True)
        output.hardlink_to(staged)
