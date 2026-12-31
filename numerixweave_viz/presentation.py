# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Presentation presets and explicit local PNG rendering."""

import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

import bpy
import numpy as np
from bpy.props import (
    BoolProperty,
    EnumProperty,
    FloatProperty,
    FloatVectorProperty,
    IntProperty,
    StringProperty,
)
from mathutils import Vector

from . import element_edges, layer_scene


class Options(bpy.types.PropertyGroup):
    preset: EnumProperty(
        name="Preset",
        items=[
            ("overview", "Scientific overview", "Stage the selected scalar cache"),
            (
                "layers",
                "Shear / spall cutaway",
                "Clip two explicitly mapped fields and outline their overlap",
            ),
            ("custom", "Custom", "Choose presentation controls"),
        ],
    )
    kind: EnumProperty(
        name="Content", items=[("overview", "Scalar cache", ""), ("layers", "Two fields", "")]
    )
    direction: EnumProperty(
        name="Camera direction",
        items=[("saved", "Saved / staged", ""), ("top", "Top", ""), ("front", "Front", "")],
    )
    palette: EnumProperty(
        name="Palette",
        items=[
            ("standard", "Scientific / orange-blue", ""),
            ("alternate", "Grayscale / green-purple", ""),
        ],
    )
    illumination: FloatProperty(
        name="Layer emission / isosurface light", default=1, min=0.01, max=100
    )
    exposure: FloatProperty(name="Exposure (stops)", default=0, min=-8, max=8)
    light: FloatProperty(
        name="Surface light",
        description="Darken faces that turn away from above left of the view. The hue stays; 0 is off",
        default=0,
        min=0,
        max=1,
    )
    line_width: FloatProperty(
        name="Element lines (pixels)",
        description="Width of the lines between elements. The cache must name them; 0 is off",
        default=0,
        min=0,
        max=20,
    )
    line_color: FloatVectorProperty(
        name="Line color", subtype="COLOR_GAMMA", default=(0, 0, 0), min=0, max=1
    )
    width: IntProperty(name="Width", default=960, min=16, max=8192)
    height: IntProperty(name="Height", default=720, min=16, max=8192)
    crop: BoolProperty(name="Limit render frame range")
    first: IntProperty(name="First frame", default=1, min=1)
    last: IntProperty(name="Last frame", default=1, min=1)
    axis: EnumProperty(name="Cut plane", items=[(a, a, "") for a in ("Y", "X", "Z", "None")])
    fraction: FloatProperty(name="Retained fraction", default=0.5, min=0, max=1)
    cache: StringProperty(
        name="Presentation cache",
        subtype="DIR_PATH",
        description="Blank uses the active visualization cache",
    )
    folder: StringProperty(name="PNG output folder", subtype="DIR_PATH")
    replace: BoolProperty(name="Replace existing presentation PNGs", default=False)
    field_s: StringProperty(name="Shear field (POINT)")
    field_t: StringProperty(name="Spall field (POINT)")
    schedule: StringProperty(name="Saved-time regions JSON", subtype="FILE_PATH")


def local_path(value, label):
    if not value.strip() or "://" in value:
        raise ValueError("Select a local " + label)
    return Path(bpy.path.abspath(value)).expanduser().resolve()


class PrepareLayers(bpy.types.Operator):
    bl_idname = "nwv.prepare_layer_cache"
    bl_label = "Prepare mapped layer cache"

    def execute(self, context):
        s, p = context.scene.nwv, context.scene.nw_presentation
        try:
            if not p.field_s.strip() or not p.field_t.strip() or p.field_s == p.field_t:
                raise ValueError("Map two distinct POINT scalar fields")
            config = (
                json.loads(local_path(p.schedule, "region schedule").read_text())
                if p.schedule
                else {}
            )
            if not p.schedule and s.time_step.strip():
                config["time_per_frame"] = float(s.time_step)
            config["fields"] = dict(d_s=p.field_s, d_t=p.field_t)
            output = local_path(p.cache or s.cache, "new cache directory")
            source = local_path(s.source, "source PVD")
            with tempfile.TemporaryDirectory() as temp:
                file = Path(temp) / "config.json"
                file.write_text(json.dumps(config))
                process = subprocess.run(
                    [
                        bpy.path.abspath(s.python),
                        str(Path(__file__).with_name("layer_worker.py")),
                        str(source),
                        str(file),
                        str(output),
                    ],
                    capture_output=True,
                    text=True,
                )
                if process.returncode:
                    raise ValueError(process.stderr.strip().splitlines()[-1])
            self.report({"INFO"}, "Layer cache prepared")
            return {"FINISHED"}
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}


def set_direction(camera, direction):
    if direction == "saved":
        return
    offset = Vector((0, 0, 1) if direction == "top" else (0, -1, 0))
    # Both builders stage the camera looking at its region center.
    if "nw_focus" not in camera:
        distance = (
            camera.data.ortho_scale * 2
            if camera.get("nw_region")
            else camera.data.ortho_scale * Vector((1.4, -1.8, 1.3)).length / 3.4
        )
        forward = camera.rotation_euler.to_quaternion() @ Vector((0, 0, -1))
        camera["nw_focus"] = list(camera.location + forward * distance)
        camera["nw_distance"] = distance
    camera.location = Vector(camera["nw_focus"]) + offset * camera["nw_distance"]
    camera.rotation_euler = (-offset).to_track_quat("-Z", "Y").to_euler()


def layer_view(cache, custom, p):
    axis = p.axis if custom else "Y"
    fraction = p.fraction if custom else 0.5
    alternate = custom and p.palette == "alternate"
    manifest = cache / "layers.json"
    if not manifest.is_file():
        raise ValueError(
            "Select a prepared layers cache, or prepare one using explicit shear and spall mappings"
        )
    content = manifest.read_bytes()
    meta = json.loads(content)
    signature = hashlib.sha256(content)
    for item in meta["frames"]:
        path = (cache / item["file"]).resolve()
        if not path.is_relative_to(cache):
            raise ValueError("Layer snapshot outside cache")
        stat = path.stat()
        signature.update(str((stat.st_size, stat.st_mtime_ns)).encode())
    key = str(
        (
            str(cache),
            signature.hexdigest(),
            axis,
            fraction,
            alternate,
            p.direction if custom else "saved",
        )
    )
    for scene in bpy.data.scenes:
        if scene.get("nw_layer_key") == key:
            return scene
    options = dict(cut_axis=None if axis == "None" else "XYZ".index(axis), fraction=fraction)
    if alternate:
        options.update(colors=((0.12, 0.9, 0.24), (0.65, 0.15, 1)), labels=("Green", "Purple"))
    scene = layer_scene.create_scene(cache, **options)
    for camera in (o for o in scene.objects if o.type == "CAMERA"):
        camera["nw_region"] = True
        set_direction(camera, p.direction if custom else "saved")
    scene["nw_layer_key"] = key
    return scene


class Apply(bpy.types.Operator):
    bl_idname = "nwv.apply_presentation"
    bl_label = "Apply / preview"

    def execute(self, context):
        original = context.scene
        p = original.nw_presentation
        try:
            cache = local_path(p.cache or original.nwv.cache, "cache directory")
            custom = p.preset == "custom"
            kind = p.kind if custom else p.preset
            metadata = cache / ("manifest.json" if kind == "overview" else "layers.json")
            if not metadata.is_file():
                raise ValueError(
                    "Select a prepared scalar cache"
                    if kind == "overview"
                    else "Select a prepared two-field cache, or supply explicit mappings below"
                )
            meta = json.loads(metadata.read_text())
            end = (
                meta["frames"][-1]["frame"]
                if kind == "layers"
                else meta.get("playback", {}).get("start_frames", [len(meta["frames"])])[-1]
            )
            first, last = (p.first, p.last) if custom and p.crop else (1, end)
            if not 1 <= first <= last <= end:
                raise ValueError(f"Choose a render range within frames 1 through {end}")
            if kind == "layers":
                scene = layer_view(cache, custom, p)
            else:
                light, line_width = (p.light, p.line_width) if custom else (0, 0)
                if (light or line_width) and meta["mode"] not in ("surface", "slice"):
                    raise ValueError("Surface light and element lines need a surface or slice")
                if line_width:  # Refuse before the scene changes, so it keeps its model.
                    with np.load(cache / meta["frames"][0]["file"]) as data:
                        element_edges(data)
                scene = next((s for s in bpy.data.scenes if s.get("nw_overview")), None)
                if scene is None:
                    # Existing NW camera/mesh names belong to the established add-on scene.
                    scene = next((s for s in bpy.data.scenes if s.objects.get("NW Result")), None)
                if scene is None:
                    scene = bpy.data.scenes.new("Scientific overview")
                context.window.scene = scene
                scene["nw_overview"] = True
                scene["nw_gray"] = custom and p.palette == "alternate"
                scene.nwv.cache = str(cache)
                if bpy.ops.nwv.load_cache() != {"FINISHED"}:
                    raise ValueError(scene.nwv.status)
                scene["nw_light"], scene["nw_line_width"] = light, line_width
                scene["nw_line_color"] = tuple(p.line_color)
                if bpy.ops.nwv.stage() != {"FINISHED"}:
                    raise ValueError(scene.nwv.status)
                camera = scene.camera
                if "nw_focus" in camera:
                    del camera["nw_focus"]
                set_direction(camera, p.direction if custom else "saved")
            context.window.scene = scene
            strength = p.illumination if custom else 1
            if kind == "layers":
                for obj in scene.objects:
                    if obj.type == "MESH" and obj.active_material:
                        for node in obj.active_material.node_tree.nodes:
                            if node.type == "EMISSION":
                                node.inputs["Strength"].default_value = strength
            elif scene.nwv.mode == "isosurface":
                scene.objects["NW Isosurface Light"].data.energy *= strength
            if scene != original:
                for prop in Options.__annotations__:
                    setattr(scene.nw_presentation, prop, getattr(p, prop))
                scene.nwv.cache = str(cache)
                scene.nwv.python, scene.nwv.source = original.nwv.python, original.nwv.source
            scene.render.resolution_x, scene.render.resolution_y = (
                (p.width, p.height) if custom else (960, 720)
            )
            scene.render.resolution_percentage = 100
            scene.view_settings.exposure = p.exposure if custom else 0
            scene.frame_start, scene.frame_end = first, last
            scene.frame_set(first)
            scene["nw_applied"] = True
            for area in context.screen.areas:
                if area.type == "VIEW_3D":
                    area.spaces.active.region_3d.view_perspective = "CAMERA"
            return {"FINISHED"}
        except Exception as exc:
            context.window.scene = original
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}


def check_frame(scene):
    if scene.get("nw_overview") and (
        not scene.nwv.ready or scene.nwv.status.startswith("Frame load failed")
    ):
        raise ValueError("Scalar frame unavailable: " + scene.nwv.status)


def render_png(scene, frame, staged, target, replace=False):
    """Render one frame to a staged file. The target only ever appears complete."""
    scene.frame_set(frame)
    check_frame(scene)
    scene.render.filepath = str(staged)
    if bpy.ops.render.render(write_still=True) != {"FINISHED"} or not staged.is_file():
        raise ValueError(f"Render failed at frame {frame}")
    if replace:
        os.replace(staged, target)
    else:
        target.hardlink_to(staged)
        staged.unlink()


class Render(bpy.types.Operator):
    bl_idname = "nwv.presentation_render"
    bl_label = "Render presentation"
    animation: BoolProperty(default=False)

    def execute(self, context):
        scene, p = context.scene, context.scene.nw_presentation
        old_frame, old_path = scene.frame_current, scene.render.filepath
        old_format = scene.render.image_settings.file_format
        try:
            if not scene.get("nw_applied") or not scene.camera:
                raise ValueError("Apply a presentation before rendering")
            folder = local_path(p.folder, "output folder")
            folder.mkdir(parents=True, exist_ok=True)
            frames = (
                range(scene.frame_start, scene.frame_end + 1) if self.animation else (old_frame,)
            )
            prefix = "frame" if self.animation else "still"

            def target(frame):
                return folder / f"{prefix}-{frame:06d}.png"

            if not p.replace and any(target(frame).exists() for frame in frames):
                raise ValueError(
                    "Output already exists. Choose another folder or enable replacement"
                )
            scene.render.image_settings.file_format = "PNG"
            with tempfile.TemporaryDirectory(dir=folder) as tmp:
                staged = Path(tmp) / "render.png"
                for frame in frames:
                    render_png(scene, frame, staged, target(frame), p.replace)
            self.report({"INFO"}, f"Wrote {len(frames)} PNG(s) to {folder}")
            return {"FINISHED"}
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        finally:
            scene.render.filepath = old_path
            scene.render.image_settings.file_format = old_format
            scene.frame_set(old_frame)


class Panel(bpy.types.Panel):
    bl_idname = "NW_PT_presentation"
    bl_label = "Presentation"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "NumerixWeave"

    def draw(self, context):
        l = self.layout
        p, s = context.scene.nw_presentation, context.scene.nwv
        l.prop(p, "preset")
        custom = p.preset == "custom"
        if custom:
            l.prop(p, "kind")
        kind = p.kind if custom else p.preset
        l.prop(p, "cache", text="Presentation cache")
        if not p.cache:
            l.label(text="Using visualization cache: " + s.cache)
        if kind == "layers":
            box = l.box()
            box.label(text="Prepare from a PVD (optional)")
            for obj, field in (
                (s, "source"),
                (s, "python"),
                (p, "field_s"),
                (p, "field_t"),
                (s, "time_step"),
                (p, "schedule"),
            ):
                box.prop(obj, field)
            box.operator("nwv.prepare_layer_cache")
        elif custom:
            box = l.box()
            box.label(text="Build a scalar cache from source (optional)")
            for field in ("source", "python", "field", "association", "component", "mode", "cache"):
                box.prop(s, field)
            box.operator("nwv.build")
        if custom:
            for field in (
                "direction",
                "palette",
                "illumination",
                "exposure",
                "width",
                "height",
                "crop",
            ):
                l.prop(p, field)
            if p.crop:
                l.prop(p, "first")
                l.prop(p, "last")
            if kind == "layers":
                l.prop(p, "axis")
                l.prop(p, "fraction")
            else:
                l.prop(p, "light")
                l.prop(p, "line_width")
                if p.line_width:
                    l.prop(p, "line_color")
        l.operator("nwv.apply_presentation")
        l.prop(p, "folder")
        l.prop(p, "replace")
        row = l.row()
        row.operator("nwv.presentation_render", text="Render still").animation = False
        row.operator("nwv.presentation_render", text="Render animation").animation = True


classes = (Options, PrepareLayers, Apply, Render, Panel)
