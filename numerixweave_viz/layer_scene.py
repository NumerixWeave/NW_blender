# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Build an editable Blender scene from prepare_layers.py output; run with --background."""

import json
import tempfile
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

MOST_CAPTION_LINES = 6
MOST_CAPTION_LETTERS = 100


def frame_captions(frames):
    """The text of each frame, or None for a cache without any."""
    captions = [frame.get("caption") for frame in frames]
    if all(caption is None for caption in captions):
        return None
    for frame, caption in zip(frames, captions):
        if caption is None:
            raise ValueError(f"Frame {frame['frame']} has no caption, but others have one")
        lines = caption.split("\n") if isinstance(caption, str) else []
        if not 1 <= len(lines) <= MOST_CAPTION_LINES or not all(
            line.strip() and len(line) <= MOST_CAPTION_LETTERS and line.isprintable()
            for line in lines
        ):
            raise ValueError(
                f"The caption of frame {frame['frame']} must be text of 1 to {MOST_CAPTION_LINES} "
                f"lines with 1 to {MOST_CAPTION_LETTERS} printable characters each"
            )
    return captions


def outline_of(arrays, name):
    """The ends of the lines of a frame, shaped (L, 2, 3), or None without an outline."""
    if "outline_points" not in arrays and "outline_lines" not in arrays:
        return None
    if "outline_points" not in arrays or "outline_lines" not in arrays:
        raise ValueError(f"{name} needs both outline_points and outline_lines")
    points, lines = arrays["outline_points"], arrays["outline_lines"]
    if (
        points.ndim != 2
        or points.shape[1] != 3
        or points.dtype.kind not in "fiu"
        or not np.isfinite(points).all()
    ):
        raise ValueError(f"outline_points of {name} must be finite numbers shaped (P, 3)")
    if (
        lines.ndim != 2
        or lines.shape[1] != 2
        or lines.dtype.kind not in "iu"
        or (lines.size and not 0 <= lines.min() <= lines.max() < len(points))
    ):
        raise ValueError(f"outline_lines of {name} must be point numbers shaped (L, 2)")
    return points[lines].astype(float)


def tubes(ends, radius):
    """Vertices and faces of a thin three-sided tube along each line. Cycles draws no bare edges."""
    along = ends[:, 1] - ends[:, 0]
    length = np.linalg.norm(along, axis=1)
    ends, along = ends[length > 0], (along / np.maximum(length, 1e-300)[:, None])[length > 0]
    # Any direction that is far from parallel to the line.
    across = np.cross(along, np.eye(3)[np.abs(along).argmin(axis=1)])
    across /= np.linalg.norm(across, axis=1)[:, None]
    other = np.cross(along, across)
    turns = np.arange(3) * 2 * np.pi / 3
    ring = radius * (
        np.cos(turns)[:, None] * across[:, None] + np.sin(turns)[:, None] * other[:, None]
    )
    vertices = (ends[:, :, None] + ring[:, None]).reshape(-1, 3)
    sides = np.array([(0, 1, 4, 3), (1, 2, 5, 4), (2, 0, 3, 5)])
    faces = (sides + 6 * np.arange(len(ends))[:, None, None]).reshape(-1, 4)
    return vertices, faces


def material(name, color, opacity=0.45):
    mat = bpy.data.materials.new(name)
    mat.diffuse_color = (*color, opacity)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    nodes.clear()
    mix = nodes.new("ShaderNodeMixShader")
    mix.inputs[0].default_value = opacity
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
    captions = frame_captions(meta["frames"])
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
    add_outlines(scene, cache, meta)
    fixed = (
        f"{labels[0]}: d_s = {meta['fields'][0]}   |   {labels[1]}: d_t = {meta['fields'][1]}"
        + "\nCell nodal mean > 0.75   |   White outline: both"
    )
    ink = bpy.data.materials.new("Legend ink")
    ink.use_nodes = True
    nodes = ink.node_tree.nodes
    emission = nodes.new("ShaderNodeEmission")
    ink.node_tree.links.new(emission.outputs[0], nodes.get("Material Output").inputs["Surface"])
    # Each text with its first frame and the frame that ends it.
    texts = []
    for body, start, stop in (
        [(fixed, 1, None)]
        if captions is None
        else [
            (text, frame["frame"], after["frame"] if after else None)
            for text, frame, after in zip(captions, frames, [*frames[1:], None])
        ]
    ):
        legend = bpy.data.curves.new("Field legend", "FONT")
        legend.body = body
        legend.materials.append(ink)
        texts.append((legend, start, stop))
    scene["nw_frame_captions"] = captions is not None
    if captions is None:
        size, lines = min(0.019, 0.90 / max(len(fixed.splitlines()[0]), 1)), 1
    else:
        # One size for all frames, so that the text does not jump.
        size = min(0.019, 1.5 / max(len(line) for c in captions for line in c.split("\n")))
        lines = max(c.count("\n") + 1 for c in captions)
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
        end = meta["regions"][idx + 1]["frame"] if idx + 1 < len(meta["regions"]) else None
        for legend, start, stop in texts:
            start = max(start, region["frame"])
            stop = min((f for f in (stop, end) if f is not None), default=None)
            if stop is not None and stop <= start:
                continue
            caption = bpy.data.objects.new("Field legend", legend)
            scene.collection.objects.link(caption)
            caption.parent = obj
            # The place holds three lines; more of them begin higher.
            above = max(lines - 3, 0) * size
            caption.location = (-0.47 * width, (-0.30 + above) * width, -width)
            caption.scale = (width * size,) * 3
            visibility(caption, start, stop)
        marker = scene.timeline_markers.new(obj.name, frame=region["frame"])
        marker.camera = obj
        if region["frame"] == 1:
            scene.camera = obj
    scene.frame_set(1)
    if cut_axis is not None:
        cut_layers(scene, cut_axis, fraction)
    return scene


def add_outlines(scene, cache, meta):
    """Draw the lines that a cache has for a frame, for example the edges of the whole part."""
    group = mat = None
    frames, regions = meta["frames"], meta["regions"]
    for idx, frame in enumerate(frames):
        with np.load(cache / frame["file"], allow_pickle=False) as arrays:
            ends = outline_of(arrays, frame["file"])
        if ends is None or not len(ends):
            continue
        if group is None:
            group = bpy.data.collections.new("Part outline")
            scene.collection.children.link(group)
            # Gray shows on a dark and on a light background.
            mat = material("Part outline", (0.35, 0.35, 0.35), 1)
        width = next(r["extent"] for r in reversed(regions) if r["frame"] <= frame["frame"])
        vertices, faces = tubes(ends, width * 0.0007)
        mesh = bpy.data.meshes.new("Part outline")
        mesh.from_pydata(vertices.tolist(), [], faces.tolist())
        mesh.update()
        mesh.materials.append(mat)
        obj = bpy.data.objects.new(f"Part outline | time {frame['time']}", mesh)
        obj["part_outline"] = True
        group.objects.link(obj)
        visibility(obj, frame["frame"], frames[idx + 1]["frame"] if idx + 1 < len(frames) else None)


def cut_layers(scene, axis, fraction=0.5, at=None, keep_above=False):
    """Open a single model-space plane through every selected boundary at every time.

    The plane lies at the coordinate `at`, else at a fraction of the size of the boundaries. The
    outline of the part stays whole.
    """
    import bmesh

    objects = [
        obj
        for obj in scene.objects
        if obj.type == "MESH" and len(obj.data.vertices) and "part_outline" not in obj
    ]
    if not objects:
        return
    if at is None:
        low = min(min(p[axis] for p in obj.bound_box) for obj in objects)
        high = max(max(p[axis] for p in obj.bound_box) for obj in objects)
        at = low + (high - low) * fraction
    plane = Vector((0, 0, 0))
    plane[axis] = at
    normal = Vector((0, 0, 0))
    normal[axis] = 1
    for obj in objects:
        bm = bmesh.new()
        try:
            bm.from_mesh(obj.data)
            geometry = list(bm.verts) + list(bm.edges) + list(bm.faces)
            bmesh.ops.bisect_plane(
                bm,
                geom=geometry,
                plane_co=plane,
                plane_no=normal,
                dist=0,
                clear_outer=not keep_above,
                clear_inner=keep_above,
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
