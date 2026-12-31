# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

bl_info = {
    "name": "NumerixWeave Viz",
    "author": "Shmuel Osovski",
    "version": (0, 5, 0),
    "blender": (4, 0, 0),
    "location": "View3D > Sidebar > NumerixWeave",
    "description": "Import VTI/VTU/PVD with explicit cell/point fields and cached animation",
    "category": "Import-Export",
}
import json
import subprocess
from bisect import bisect_right
from itertools import pairwise
from pathlib import Path

import bpy
import numpy as np
from bpy.app.handlers import persistent
from bpy.props import (
    BoolProperty,
    EnumProperty,
    FloatProperty,
    IntProperty,
    PointerProperty,
    StringProperty,
)
from mathutils import Vector

# Largest part of the linear color that the light may take away. What is left shows
# at more than half of its display brightness.
DARKEST = 0.7
# Direction to the light in camera axes: from above left, 50 degrees off the view.
# In the staged view it keeps the top, front and right faces of a box about equally
# far apart. A light at the camera would show them almost alike.
LIGHT = Vector((-0.34, 0.69, 0.64)).normalized()


def worker(settings, args):
    executable = bpy.path.abspath(settings.python)
    result = subprocess.run(
        [executable, str(Path(__file__).with_name("worker.py")), *args],
        capture_output=True,
        text=True,
        timeout=1800,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip()[-1800:] or result.stdout[-1800:])
    return json.loads(result.stdout)


def palette(v, gray=False):
    if gray:
        return np.repeat(np.clip(v, 0, 1)[:, None], 3, axis=1)
    # Explicit blue-cyan-yellow ramp, independent of scene illumination.
    anchors = np.array(
        [[0.05, 0.08, 0.45], [0.05, 0.55, 0.75], [0.45, 0.8, 0.42], [1.0, 0.9, 0.08]]
    )
    t = np.clip(v, 0, 1) * 3
    i = np.minimum(t.astype(int), 2)
    return anchors[i] * (1 - (t - i))[..., None] + anchors[i + 1] * (t - i)[..., None]


def linear(rgb):
    """Convert display (sRGB) colors to the scene's linear values."""
    rgb = np.asarray(rgb, dtype=float)
    return np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)


def scene_palette(v, scene):
    """Colors of the scene: its own stops when "nw_colors" is set, else a built-in ramp.

    The property holds [place, red, green, blue] rows as one flat list of
    display colors. Places increase from 0 to 1.
    """
    stops = scene.get("nw_colors")
    if stops is None:
        return palette(v, scene.get("nw_gray", False))
    stops = np.array(stops).reshape(-1, 4)
    return linear(np.column_stack([np.interp(v, stops[:, 0], c) for c in stops[:, 1:].T]))


def element_edges(data):
    if "element_edges" not in data:
        raise ValueError("Lines need the array element_edges in every cache frame")
    edges = data["element_edges"]
    if edges.dtype != bool or edges.shape != data["triangles"].shape:
        raise ValueError("element_edges must hold one boolean per triangle side, shape (n, 3)")
    return edges


def edge_distances(data, scene, matrix):
    """Distance in pixels from each triangle corner to the element edges of its triangle.

    Column k belongs to the side opposite corner k. The distances are multiplied by
    the depth under a perspective camera. They are then linear over a triangle, so
    a shader that divides by the depth gets the exact distance at every pixel.
    """
    triangles, edges = data["triangles"], element_edges(data)
    render, camera = scene.render, scene.camera
    size = np.array([render.resolution_x, render.resolution_y]) * render.resolution_percentage / 100
    view = np.array(camera.matrix_world.inverted() @ matrix)
    x, y, z = (data["vertices"] * scene.nwv.scale @ view[:3, :3].T + view[:3, 3]).T
    corners = np.array(camera.data.view_frame(scene=scene))
    low, high = corners.min(axis=0), corners.max(axis=0)
    depth = np.ones_like(z)
    if camera.data.type == "PERSP":
        depth = -z
        low, high = low / -low[2], high / -low[2]
    points = np.column_stack(
        [
            (x - low[0] * depth) * size[0] / (high[0] - low[0]),
            (y - low[1] * depth) * size[1] / (high[1] - low[1]),
            depth,
        ]
    )[triangles]
    # Farther than any line is wide, for sides that are not element edges.
    distances = np.repeat(points[:, :, 2:] * 1e6, 3, axis=2)
    for side in range(3):
        opposite = (side + 2) % 3
        line = np.cross(points[:, side], points[:, (side + 1) % 3])
        length = np.hypot(line[:, 0], line[:, 1])
        drawn = edges[:, side] & (length > 0)  # A side seen end-on has no direction.
        distances[drawn, :, opposite] = 0
        height = np.abs((line * points[:, opposite]).sum(axis=1))
        distances[drawn, opposite, opposite] = height[drawn] / length[drawn]
    return distances


def surface_material(camera, light, line_width, line_color):
    """Emission as in NW Scientific, darkened by angle and with lines between elements."""
    mat = bpy.data.materials.get("NW Surface") or bpy.data.materials.new("NW Surface")
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()

    def math(operation, *inputs):
        node = nodes.new("ShaderNodeMath")
        node.operation = operation
        for socket, value in zip(node.inputs, inputs):
            if isinstance(value, bpy.types.NodeSocket):
                links.new(value, socket)
            else:
                socket.default_value = value
        return node.outputs[0]

    color = nodes.new("ShaderNodeVertexColor")
    color.layer_name = "NW Color"
    surface = nodes.new("ShaderNodeEmission")
    links.new(color.outputs["Color"], surface.inputs["Color"])
    if light:
        # The flat normal, so shared and separate vertices look the same.
        geometry = nodes.new("ShaderNodeNewGeometry")
        to_view, to_light = (nodes.new("ShaderNodeVectorMath") for _ in range(2))
        for node in (to_view, to_light):
            node.operation = "DOT_PRODUCT"
            links.new(geometry.outputs["True Normal"], node.inputs[0])
        links.new(geometry.outputs["Incoming"], to_view.inputs[1])
        to_light.inputs[1].default_value = camera.matrix_world.to_3x3().normalized() @ LIGHT
        # The order of the corners may point the normal away from the view.
        side = math("SIGN", to_view.outputs["Value"])
        cosine = math("MULTIPLY", side, to_light.outputs["Value"])
        # A visible face is at most 140 degrees from the light, where the cosine is -0.77.
        dark = math("MULTIPLY", math("SUBTRACT", 1, cosine), light * DARKEST / 1.77)
        links.new(math("SUBTRACT", 1, math("MINIMUM", dark, light * DARKEST)), surface.inputs[1])
    result = surface.outputs[0]
    if line_width:
        edge = nodes.new("ShaderNodeAttribute")
        edge.attribute_name = "NW Edge"
        sides = nodes.new("ShaderNodeSeparateXYZ")
        links.new(edge.outputs["Vector"], sides.inputs[0])
        nearest = math("MINIMUM", math("MINIMUM", *sides.outputs[:2]), sides.outputs[2])
        if camera.data.type == "PERSP":
            depth = nodes.new("ShaderNodeCameraData").outputs["View Z Depth"]
            nearest = math("DIVIDE", nearest, depth)
        ink = nodes.new("ShaderNodeEmission")
        ink.inputs["Color"].default_value = (*line_color, 1)
        mix = nodes.new("ShaderNodeMixShader")
        # Each of the two faces at an edge draws half of the line.
        links.new(math("LESS_THAN", nearest, line_width / 2), mix.inputs[0])
        links.new(result, mix.inputs[1])
        links.new(ink.outputs[0], mix.inputs[2])
        result = mix.outputs[0]
    links.new(result, nodes.new("ShaderNodeOutputMaterial").inputs["Surface"])
    return mat


def set_timeline(scene, manifest):
    frames = manifest["frames"]
    end = len(frames)
    if "playback" in manifest:
        starts = manifest["playback"]["start_frames"]
        if (
            len(starts) != len(frames)
            or starts[0] != 1
            or starts[-1] > 1048574
            or any(type(n) is not int for n in starts)
            or any(b <= a for a, b in pairwise(starts))
        ):
            raise ValueError("Invalid saved-time frame schedule")
        end = starts[-1]
    scene.frame_start = 1
    scene.frame_end = end
    scene.frame_set(1)


def display(scene, index):
    s = scene.nwv
    directory = Path(bpy.path.abspath(s.cache))
    manifest = json.loads((directory / "manifest.json").read_text())
    frames = manifest["frames"]
    if "playback" in manifest:
        index = bisect_right(manifest["playback"]["start_frames"], index + 1) - 1
    index = max(0, min(index, len(frames) - 1))
    frame = frames[index]
    filename = frame.get("file", f"frame_{index:06d}.npz") if isinstance(frame, dict) else frame
    data = np.load(directory / filename)
    # A scene may show the cache over its own range and with its own title.
    lo, hi = manifest["range"] = list(scene.get("nw_range", manifest["range"]))
    mat = bpy.data.materials.get("NW Scientific") or bpy.data.materials.new("NW Scientific")
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    em = nodes.new("ShaderNodeEmission")
    color = nodes.new("ShaderNodeVertexColor")
    color.layer_name = "NW Color"
    mat.node_tree.links.new(color.outputs["Color"], em.inputs["Color"])
    mat.node_tree.links.new(em.outputs[0], out.inputs["Surface"])
    flat_colors = manifest["mode"] in ("surface", "slice")
    light = scene.get("nw_light", 0) if flat_colors else 0
    line_width = scene.get("nw_line_width", 0) if flat_colors else 0
    if scene.camera is None:  # Both depend on the view. Staging the camera draws again.
        light = line_width = 0
    if manifest["mode"] == "volume":
        from . import volume

        obj = volume.build(scene, data, manifest, s.scale)
    else:
        vertices, triangles, values = data["vertices"], data["triangles"], data["values"]
        mesh = bpy.data.meshes.new("NW mesh")
        mesh.from_pydata((vertices * s.scale).tolist(), [], triangles.tolist())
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
        flat = values.reshape(-1)
        # A range with equal ends gives every value the first color.
        normalized = np.nan_to_num((flat - lo) / (hi - lo if hi > lo else np.inf), nan=0)
        rgba = np.column_stack((scene_palette(normalized, scene), np.ones(len(flat))))
        rgba[~np.isfinite(flat), :3] = linear(scene.get("nw_missing", (1, 0, 1)))
        attr = mesh.color_attributes.new(name="NW Color", type="FLOAT_COLOR", domain="CORNER")
        attr.data.foreach_set("color", rgba.astype(np.float32).ravel())
        if manifest["mode"] == "isosurface":
            mat = bpy.data.materials.get("NW Isosurface") or bpy.data.materials.new("NW Isosurface")
            mat.use_nodes = True
            nodes = mat.node_tree.nodes
            nodes.clear()
            out = nodes.new("ShaderNodeOutputMaterial")
            shader = nodes.new("ShaderNodeBsdfPrincipled")
            color = nodes.new("ShaderNodeVertexColor")
            color.layer_name = "NW Color"
            mat.node_tree.links.new(color.outputs["Color"], shader.inputs["Base Color"])
            mat.node_tree.links.new(color.outputs["Color"], shader.inputs["Emission Color"])
            shader.inputs["Emission Strength"].default_value = 0.12
            shader.inputs["Roughness"].default_value = 0.5
            mat.node_tree.links.new(shader.outputs[0], out.inputs["Surface"])
        elif light or line_width:
            if line_width:
                distances = edge_distances(data, scene, obj.matrix_world)
                attr = mesh.attributes.new(name="NW Edge", type="FLOAT_VECTOR", domain="CORNER")
                attr.data.foreach_set("vector", distances.astype(np.float32).ravel())
            line_color = linear(scene["nw_line_color"])
            mat = surface_material(scene.camera, light, line_width, line_color)
        mesh.materials.append(mat)
    times = manifest.get("times", [])
    time = times[index] if times else (frame.get("time") if isinstance(frame, dict) else None)
    label = f"{manifest['field']} | {manifest['association']} | component {manifest['component']}\nrange {lo:.5g} to {hi:.5g} | time {time} (source units)"
    if manifest.get("derived"):
        label = f"von Mises stress ({manifest['field']}) | {manifest['association']}\nrange {lo:.5g} to {hi:.5g} | time {time} (source units)"
    if light:
        label += " | shaded by angle, darker than the scale"
    if manifest.get("source_quadrature"):
        label += "\nHex8 center sample per cell"
    unit = manifest.get("field_unit", {}).get("label")
    if unit:
        label += f"\nfield unit: {unit} ({manifest['field_unit']['source']})"
        declared = manifest["field_unit"].get("declared")
        if declared and manifest["field_unit"]["source"] == "override":
            label += f", source declared {declared}"
    if manifest.get("warp"):
        warp = manifest["warp"]
        label += f"\nwarp: {warp['scale']:g} x {warp['field']}"
    if manifest["mode"] == "volume":
        label += "\nvolume: color/opacity composited, not a quantitative surface map"
    if manifest["mode"] == "isosurface":
        label += (
            f"\niso={manifest['iso_value']:.5g}; cell data averaged to points"
            if manifest["association"] == "CELL"
            else f"\niso={manifest['iso_value']:.5g}"
        )
    if "second_iso" in manifest:
        label += f" | second iso={manifest['second_iso']:.5g}"
    if "nw_title" in scene:
        label = "\n".join([scene["nw_title"], *label.split("\n")[1:]])
    text = scene.objects.get("NW Caption")
    if text:
        text.data.body = label
    bar = scene.objects.get("NW Colorbar")
    if bar:
        n = len(bar.data.polygons)
        colors = scene_palette(np.linspace(0, 1, n), scene)
        rgba = np.column_stack([np.repeat(colors, 4, axis=0), np.ones(n * 4)])
        bar.data.color_attributes["NW Color"].data.foreach_set(
            "color", rgba.astype(np.float32).ravel()
        )
    obj.hide_render = False
    s.status = f"Frame {index + 1}/{len(frames)}; time {time}; range [{lo:.5g}, {hi:.5g}]"
    return obj


@persistent
def frame_changed(scene, *_):
    if not hasattr(scene, "nwv") or not scene.nwv.ready:
        return
    try:
        display(scene, scene.frame_current - 1)
    except Exception as e:
        scene.nwv.status = "Frame load failed: " + str(e)
        # Fail explicitly during rendering rather than silently render stale geometry.
        obj = scene.objects.get("NW Result")
        if obj:
            obj.hide_render = True
        print("NumerixWeave frame error:", e)


class NWSettings(bpy.types.PropertyGroup):
    source: StringProperty(name="VTI / VTU / PVTU / PVD", subtype="FILE_PATH")
    python: StringProperty(name="Worker Python", subtype="FILE_PATH", default="python3")
    cache: StringProperty(name="Cache folder", subtype="DIR_PATH", default="//nw_cache")
    field: StringProperty(name="Field", default="phis")
    association: EnumProperty(
        name="Association",
        items=[
            ("CELL", "Cell data", "Preserve discontinuous cell values"),
            ("POINT", "Point data", "Interpolate point values on faces"),
        ],
    )
    component: StringProperty(
        name="Component",
        default="0",
        description="Zero-based index, magnitude, or dominant. phis/c should use index or dominant, not magnitude",
    )
    time_step: StringProperty(
        name="Source time per frame",
        default="",
        description="Optional positive PVD time increment; hold each sample until the next saved time",
    )
    stress_layout: EnumProperty(
        name="Stress calculation",
        items=[
            ("none", "Source field", "Use the selected component"),
            ("row-major-9", "von Mises: row-major 3 x 3", "Symmetric Cauchy stress tensor"),
            (
                "xx-yy-zz-xy-xz-yz",
                "von Mises: xx yy zz xy xz yz",
                "Symmetric Cauchy stress with physical shear components",
            ),
        ],
    )
    field_unit: StringProperty(
        name="Field unit override", default="", description="Label only, no unit conversion"
    )
    warp_field: StringProperty(
        name="VTU displacement field",
        default="",
        description="Optional three-component point vector added to stored coordinates",
    )
    warp_scale: FloatProperty(name="Signed warp scale", default=1)
    mode: EnumProperty(
        name="Geometry",
        items=[
            ("surface", "Outer surface", "Boundary faces, no volume rendering"),
            ("slice", "Slice", "Plane through the dataset"),
            (
                "isosurface",
                "Isosurface",
                "CELL data explicitly averaged to points before contouring",
            ),
            (
                "volume",
                "Volume",
                "VTI cells or explicitly resampled VTU; masked participating medium",
            ),
        ],
    )
    surface_subdivisions: IntProperty(
        name="Quadratic surface subdivisions", default=1, min=0, max=3
    )
    integration_provenance: StringProperty(
        name="Integration note (user-declared)",
        default="",
        description="Optional provenance only. GP scheme is not inferred from VTU geometry or recovered from cell averages",
    )
    iso_value: FloatProperty(name="Isovalue", default=0.5)
    dual_iso: BoolProperty(name="Second isosurface")
    second_iso: FloatProperty(name="Upper isovalue", default=0.75)
    time_zoom: BoolProperty(name="Zoom to saved time window")
    time_start: StringProperty(name="Start source time", default="0")
    time_end: StringProperty(name="End source time", default="1")
    sample_vti_points: BoolProperty(name="Sample VTI points at cell centers", default=False)
    resample_vtu: BoolProperty(name="Resample VTU volume explicitly", default=False)
    resolution_x: IntProperty(name="Voxels X", default=128, min=2, max=1024)
    resolution_y: IntProperty(name="Voxels Y", default=128, min=2, max=1024)
    resolution_z: IntProperty(name="Voxels Z", default=128, min=2, max=1024)
    memory_mib: IntProperty(name="Output working budget (MiB)", default=1024, min=32, max=65536)
    volume_cutoff: FloatProperty(name="Opacity cutoff (normalized)", default=0.1, min=0, max=0.999)
    volume_gamma: FloatProperty(name="Opacity gamma", default=1, min=0.05, max=10)
    volume_density: FloatProperty(name="Optical depth scale", default=3, min=0, max=100)
    volume_emission: FloatProperty(name="Emission scale", default=2, min=0, max=100)
    axis: EnumProperty(name="Slice normal", items=[(a, a, "") for a in "XYZ"], default="Z")
    fraction: FloatProperty(name="Slice position", default=0.5, min=0, max=1)
    scale: FloatProperty(
        name="Display scale",
        default=1,
        min=1e-15,
        description="Explicit visual multiplier; source coordinates and units are not reinterpreted",
    )
    manual_range: BoolProperty(name="Fixed range", default=False)
    range_min: FloatProperty(name="Minimum", default=0)
    range_max: FloatProperty(name="Maximum", default=1)
    info: StringProperty(default="Choose a source, then Inspect.")
    status: StringProperty(default="")
    ready: BoolProperty(default=False)


class NWInspect(bpy.types.Operator):
    bl_idname = "nwv.inspect"
    bl_label = "1. Inspect source"
    bl_description = "Read available fields and actual sequence times"

    def execute(self, context):
        s = context.scene.nwv
        try:
            r = worker(s, ["inspect", bpy.path.abspath(s.source)])
            s.info = json.dumps(r, indent=2)
            block = bpy.data.texts.get("NW Source Inspection") or bpy.data.texts.new(
                "NW Source Inspection"
            )
            block.clear()
            block.write(s.info)
            self.report({"INFO"}, "Inspection saved to Text Editor: NW Source Inspection")
            return {"FINISHED"}
        except Exception as e:
            self.report({"ERROR"}, str(e))
            s.status = str(e)
            return {"CANCELLED"}


class NWSelectField(bpy.types.Operator):
    bl_idname = "nwv.select_field"
    bl_label = "Select field"
    name: StringProperty()
    association: StringProperty()

    def execute(self, context):
        context.scene.nwv.field = self.name
        context.scene.nwv.association = self.association
        context.scene.nwv.component = "0"
        context.scene.nwv.stress_layout = "none"
        context.scene.nwv.field_unit = ""
        return {"FINISHED"}


class NWBuild(bpy.types.Operator):
    bl_idname = "nwv.build"
    bl_label = "2. Build / refresh preview"
    bl_description = "Convert all frames using one global color range; can take minutes"

    def execute(self, context):
        s = context.scene.nwv
        s.ready = False
        try:
            args = [
                "convert",
                bpy.path.abspath(s.source),
                "--output",
                bpy.path.abspath(s.cache),
                "--field",
                s.field,
                "--association",
                s.association,
                "--component",
                s.component,
                "--mode",
                s.mode,
                "--axis",
                s.axis,
                "--fraction",
                str(s.fraction),
                "--iso-value",
                str(s.iso_value),
                "--surface-subdivisions",
                str(s.surface_subdivisions),
            ]
            if s.mode == "isosurface" and s.dual_iso:
                args += ["--second-iso", str(s.second_iso)]
            if s.time_zoom:
                args += ["--time-window", s.time_start, s.time_end]
            if s.time_step.strip():
                args += ["--time-step", s.time_step.strip()]
            if s.stress_layout != "none":
                args += ["--von-mises", s.stress_layout]
            if s.field_unit:
                args += ["--field-unit", s.field_unit]
            if s.warp_field:
                args += ["--warp-field", s.warp_field, "--warp-scale", str(s.warp_scale)]
            if s.integration_provenance:
                args += ["--integration-provenance", s.integration_provenance]
            if s.sample_vti_points:
                args += ["--sample-vti-points"]
            if s.resample_vtu:
                args += [
                    "--resample-vtu",
                    "--volume-resolution",
                    str(s.resolution_x),
                    str(s.resolution_y),
                    str(s.resolution_z),
                    "--memory-mib",
                    str(s.memory_mib),
                ]
            if s.manual_range:
                args += ["--range-min", str(s.range_min), "--range-max", str(s.range_max)]
            worker(s, args)
            manifest = json.loads((Path(bpy.path.abspath(s.cache)) / "manifest.json").read_text())
            # Light and lines belong to the applied preset. The new cache may not name its edges.
            context.scene["nw_light"] = context.scene["nw_line_width"] = 0
            set_timeline(context.scene, manifest)
            obj = display(context.scene, 0)
            obj.hide_render = False
            s.ready = True
            context.view_layer.objects.active = obj
            obj.select_set(True)
            self.report({"INFO"}, "Cache built. Timeline ready.")
            return {"FINISHED"}
        except Exception as e:
            self.report({"ERROR"}, str(e))
            s.status = str(e)
            return {"CANCELLED"}


class NWLoadCache(bpy.types.Operator):
    bl_idname = "nwv.load_cache"
    bl_label = "Load prepared cache (no converter)"
    bl_description = (
        "Load a completed cache produced by prepare_cache.py; only the current frame enters memory"
    )

    def execute(self, context):
        scene = context.scene
        s = scene.nwv
        s.ready = False
        try:
            directory = Path(bpy.path.abspath(s.cache)).resolve()
            manifest = json.loads((directory / "manifest.json").read_text())
            frames = manifest["frames"]
            block = bpy.data.texts.get("NW Cache Metadata") or bpy.data.texts.new(
                "NW Cache Metadata"
            )
            block.clear()
            block.write(json.dumps(manifest, indent=2))
            if not frames:
                raise ValueError("Cache has no frames")
            if manifest.get("mode") not in ("surface", "slice", "isosurface", "volume"):
                raise ValueError("Unsupported cache mode")
            for frame in frames:
                path = (directory / frame["file"]).resolve()
                if not path.is_relative_to(directory) or not path.is_file():
                    raise ValueError("Cache frame is missing or outside the cache folder")
            if not np.isfinite(manifest["range"]).all():
                raise ValueError("Cache range is not finite")
            s.mode = manifest["mode"]
            s.field = manifest["field"]
            s.association = manifest["association"]
            s.component = manifest["component"]
            s.manual_range = True
            s.range_min = manifest["range"][0]
            s.range_max = manifest["range"][1]
            s.iso_value = manifest.get("iso_value", 0.5)
            s.dual_iso = "second_iso" in manifest
            s.second_iso = manifest.get("second_iso", 0.75)
            s.time_zoom = "time_window" in manifest
            s.time_start, s.time_end = map(str, manifest.get("time_window", (0, 1)))
            s.surface_subdivisions = manifest.get("surface_subdivisions", 1)
            s.sample_vti_points = (
                manifest.get("resampling") == "trilinear scalar sampling at VTI cell centers"
            )
            s.stress_layout = manifest.get("derived", {}).get("layout", "none")
            unit = manifest.get("field_unit", {})
            s.field_unit = unit.get("label", "") if unit.get("source") == "override" else ""
            warp = manifest.get("warp", {})
            s.warp_field = warp.get("field", "")
            s.warp_scale = warp.get("scale", 1)
            provenance = manifest.get("integration_provenance", {})
            s.integration_provenance = (
                provenance.get("label", "") if provenance.get("source") == "USER_DECLARED" else ""
            )
            s.time_step = (
                str(manifest["playback"]["time_per_frame"]) if "playback" in manifest else ""
            )
            # As in a build, the cache is first shown without light and lines.
            scene["nw_light"] = scene["nw_line_width"] = 0
            set_timeline(scene, manifest)
            obj = display(scene, 0)
            obj.hide_render = False
            s.ready = True
            context.view_layer.objects.active = obj
            obj.select_set(True)
            self.report(
                {"INFO"},
                "Prepared cache loaded. Frame camera next. External Python is not used for cached playback.",
            )
            return {"FINISHED"}
        except Exception as e:
            obj = scene.objects.get("NW Result")
            if obj:
                obj.hide_render = True
            s.status = str(e)
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}


class NWRefresh(bpy.types.Operator):
    bl_idname = "nwv.refresh"
    bl_label = "Update display / transfer function"

    def execute(self, context):
        try:
            display(context.scene, context.scene.frame_current - 1)
            return {"FINISHED"}
        except Exception as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}


class NWStage(bpy.types.Operator):
    bl_idname = "nwv.stage"
    bl_label = "3. Frame camera + caption"
    bl_description = "Create/update only NW camera and caption; leave other scene objects unchanged"

    def execute(self, context):
        scene = context.scene
        obj = scene.objects.get("NW Result")
        if obj is None:
            self.report({"ERROR"}, "Build preview first")
            return {"CANCELLED"}
        manifest = json.loads(
            (Path(bpy.path.abspath(scene.nwv.cache)) / "manifest.json").read_text()
        )
        b = manifest["bounds"]
        scale = scene.nwv.scale
        points = [
            Vector((x * scale, y * scale, z * scale))
            for x in b[0:2]
            for y in b[2:4]
            for z in b[4:6]
        ]
        center = sum(points, Vector()) / 8
        radius = max((p - center).length for p in points) or 1
        camera = scene.objects.get("NW Camera")
        if camera is None:
            camera = bpy.data.objects.new("NW Camera", bpy.data.cameras.new("NW Camera"))
            scene.collection.objects.link(camera)
        camera.location = center + Vector((1.4, -1.8, 1.3)) * radius
        camera.rotation_euler = (center - camera.location).to_track_quat("-Z", "Y").to_euler()
        camera.data.type = "ORTHO"
        camera.data.ortho_scale = radius * 3.4
        camera.data.clip_start = max(radius * 0.0001, 1e-6)
        camera.data.clip_end = radius * 100
        scene.camera = camera
        light = scene.objects.get("NW Isosurface Light")
        if manifest["mode"] == "isosurface":
            if light is None:
                light = bpy.data.objects.new(
                    "NW Isosurface Light", bpy.data.lights.new("NW Isosurface Light", "AREA")
                )
                scene.collection.objects.link(light)
            light.location = center + Vector((-1.5, -2, 3)) * radius
            light.rotation_euler = (center - light.location).to_track_quat("-Z", "Y").to_euler()
            light.data.energy = radius * radius * 500
            light.data.shape = "DISK"
            light.data.size = radius * 2
        if light:
            light.hide_render = manifest["mode"] != "isosurface"
        label = scene.objects.get("NW Caption")
        if label is None:
            curve = bpy.data.curves.new("NW Caption", "FONT")
            label = bpy.data.objects.new("NW Caption", curve)
            scene.collection.objects.link(label)
        label.parent = camera
        label.location = (-radius * 1.5, -radius * 0.85, -radius * 3)
        label.rotation_euler = (0, 0, 0)
        label.data.size = radius * 0.05
        captionmat = bpy.data.materials.get("NW Caption Ink") or bpy.data.materials.new(
            "NW Caption Ink"
        )
        captionmat.diffuse_color = (1, 1, 1, 1)
        captionmat.use_nodes = True
        nodes = captionmat.node_tree.nodes
        nodes.clear()
        em = nodes.new("ShaderNodeEmission")
        em.inputs[0].default_value = (1, 1, 1, 1)
        out = nodes.new("ShaderNodeOutputMaterial")
        captionmat.node_tree.links.new(em.outputs[0], out.inputs["Surface"])
        label.data.materials.clear()
        label.data.materials.append(captionmat)
        bar = scene.objects.get("NW Colorbar")
        if bar:
            old = bar.data
            bpy.data.objects.remove(bar, do_unlink=True)
            if old.users == 0:
                bpy.data.meshes.remove(old)
        n = (
            max(1, int(manifest["range"][1] - manifest["range"][0]) + 1)
            if manifest["component"] == "dominant"
            else 32
        )
        n = min(n, 256)
        verts = []
        faces = []
        for i in range(n):
            x0 = -radius * 1.5 + radius * 1.6 * i / n
            x1 = -radius * 1.5 + radius * 1.6 * (i + 1) / n
            verts.extend(
                [
                    (x0, -radius * 1.08, -radius * 3),
                    (x1, -radius * 1.08, -radius * 3),
                    (x1, -radius * 1.02, -radius * 3),
                    (x0, -radius * 1.02, -radius * 3),
                ]
            )
            faces.append(tuple(range(i * 4, i * 4 + 4)))
        mesh = bpy.data.meshes.new("NW Colorbar")
        mesh.from_pydata(verts, [], faces)
        mesh.color_attributes.new(name="NW Color", type="FLOAT_COLOR", domain="CORNER")
        bar = bpy.data.objects.new("NW Colorbar", mesh)
        scene.collection.objects.link(bar)
        bar.parent = camera
        mesh.materials.append(bpy.data.materials["NW Scientific"])
        scene.render.use_lock_interface = True
        if manifest["mode"] == "volume":
            scene.render.engine = "CYCLES"
        else:
            try:
                scene.render.engine = "BLENDER_EEVEE"
            except TypeError:  # Blender releases using the Eevee Next identifier
                scene.render.engine = "BLENDER_EEVEE_NEXT"
        if manifest["mode"] == "volume":
            scene.cycles.samples = 32
            scene.cycles.use_denoising = False
            # The 5.3 null-scattering octree can abort on thin model-unit boxes.
            if hasattr(scene.cycles, "volume_biased"):
                scene.cycles.volume_biased = True
        scene.render.resolution_x = 1400
        scene.render.resolution_y = 1000
        scene.render.resolution_percentage = 100
        scene.view_settings.view_transform = "Standard"
        scene.view_settings.look = "None"
        scene.view_settings.exposure = 0
        scene.view_settings.gamma = 1
        if scene.world is None:
            scene.world = bpy.data.worlds.new("NW World")
        scene.world.color = (0.025, 0.025, 0.025)
        display(scene, scene.frame_current - 1)
        self.report(
            {"INFO"},
            "Camera ready. F12 renders image; Ctrl-F12 renders animation. Other scene objects were not removed.",
        )
        return {"FINISHED"}


class NWPanel(bpy.types.Panel):
    bl_label = "NumerixWeave Viz"
    bl_idname = "NW_PT_viz"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "NumerixWeave"

    def draw(self, context):
        l = self.layout
        s = context.scene.nwv
        l.prop(s, "python")
        l.prop(s, "source")
        l.operator("nwv.inspect")
        try:
            info = json.loads(s.info)
            l.label(text=f"{info['frame_count']} saved snapshots")
            for field in info["fields"]:
                op = l.operator(
                    "nwv.select_field",
                    text=f"{field['name']} ({field['association']}, {field['components']} components)",
                )
                op.name = field["name"]
                op.association = field["association"]
        except (ValueError, KeyError):
            pass
        l.prop(s, "field")
        l.prop(s, "association")
        l.prop(s, "component")
        l.prop(s, "stress_layout")
        l.prop(s, "field_unit")
        l.prop(s, "warp_field")
        if s.warp_field:
            l.prop(s, "warp_scale")
        l.prop(s, "mode")
        if s.mode == "surface":
            l.prop(s, "surface_subdivisions")
        l.prop(s, "integration_provenance")
        if s.mode == "isosurface":
            l.prop(s, "dual_iso")
            if s.dual_iso:
                l.prop(s, "second_iso")
            l.prop(s, "iso_value")
            l.label(text="Cell data is averaged to points.")
        if s.mode == "volume":
            if s.association == "POINT":
                l.prop(s, "sample_vti_points")
            l.prop(s, "volume_cutoff")
            l.prop(s, "volume_gamma")
            l.prop(s, "volume_density")
            l.prop(s, "volume_emission")
            l.prop(s, "resample_vtu")
            if s.resample_vtu:
                l.prop(s, "resolution_x")
                l.prop(s, "resolution_y")
                l.prop(s, "resolution_z")
                l.prop(s, "memory_mib")
            l.label(text="Outside-domain cells are masked transparent.")
        if s.mode == "slice":
            l.prop(s, "axis")
            l.prop(s, "fraction")
        l.prop(s, "scale")
        l.prop(s, "manual_range")
        if s.manual_range:
            l.prop(s, "range_min")
            l.prop(s, "range_max")
        l.prop(s, "cache")
        l.operator("nwv.load_cache")
        l.operator("nwv.build")
        l.operator("nwv.stage")
        l.operator("nwv.refresh")
        l.label(text="Source units retained. No automatic deformation.")
        l.prop(s, "time_step")
        l.prop(s, "time_zoom")
        if s.time_zoom:
            l.prop(s, "time_start")
            l.prop(s, "time_end")
        l.label(text=s.status[:90])


from . import presentation

classes = [
    NWSettings,
    NWInspect,
    NWSelectField,
    NWBuild,
    NWLoadCache,
    NWRefresh,
    NWStage,
    NWPanel,
    *presentation.classes,
]


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.nw_presentation = PointerProperty(type=presentation.Options)
    bpy.types.Scene.nwv = PointerProperty(type=NWSettings)
    if frame_changed not in bpy.app.handlers.frame_change_post:
        bpy.app.handlers.frame_change_post.append(frame_changed)


def unregister():
    if frame_changed in bpy.app.handlers.frame_change_post:
        bpy.app.handlers.frame_change_post.remove(frame_changed)
    del bpy.types.Scene.nw_presentation
    del bpy.types.Scene.nwv
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
