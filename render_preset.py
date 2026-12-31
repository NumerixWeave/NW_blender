# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Draw a prepared cache with a presentation preset, started by another program.

blender -b --factory-startup --python-exit-code 1 --python render_preset.py -- REQUEST.json
"""

import json
import math
import os
import shutil
import signal
import sys
import threading
import time
import traceback
from dataclasses import MISSING, dataclass, fields
from itertools import pairwise
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nw_render.spec import Camera, _check_keys, _limits, _number, _vector

PREFIX = "NW_RENDER "
_LAST_FRAME = 1_048_574  # Same ceiling as the worker's Blender playback schedule.
LEGEND_STRIP = 0.21  # Part of the height that holds the caption of a scalar cache and its colorbar.
_output_lock = threading.Lock()


def _color(name, value):
    color = _vector(name, value)
    if not all(0 <= v <= 1 for v in color):
        raise ValueError(f"{name} RGB components must be in [0, 1]")
    return color


def _integer(name, value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name} must be an integer in [{low}, {high}]")


def _choice(name, value, choices):
    if type(value) is not str or value not in choices:
        raise ValueError(f"{name} must be one of {choices}")


def _folder(name, value):
    if type(value) is not str or "\0" in value or not Path(value).is_absolute():
        raise ValueError(f"{name} must be an absolute path")
    # Blender reads a leading // as relative to the open file.
    if value.startswith("//") or "://" in value:
        raise ValueError(f"{name} must be a local path")
    return Path(value)


def _stops(value):
    if not isinstance(value, (list, tuple)) or not 2 <= len(value) <= 256:
        raise ValueError("colors must be a list of 2 to 256 [place, red, green, blue] entries")
    stops = tuple(_vector("each entry of colors", stop, 4) for stop in value)
    for stop in stops:
        _color("colors", stop[1:])
    places = [stop[0] for stop in stops]
    if places[0] != 0 or places[-1] != 1 or any(b <= a for a, b in pairwise(places)):
        raise ValueError("colors places must increase from 0 to 1")
    return stops


@dataclass(frozen=True, slots=True)
class PerspectiveCamera:
    """Perspective view in data coordinates. The angle is vertical, in degrees."""

    position: tuple[float, float, float]
    target: tuple[float, float, float]
    up: tuple[float, float, float]
    view_angle: float

    def __post_init__(self):
        checked = Camera(self.position, self.target, self.up, 1)
        for name in ("position", "target", "up"):
            object.__setattr__(self, name, getattr(checked, name))
        angle = _number("view_angle", self.view_angle)
        if not 1 <= angle <= 170:
            raise ValueError("view_angle must be in [1, 170] degrees")
        object.__setattr__(self, "view_angle", angle)


def _camera(data):
    if not isinstance(data, dict):
        raise ValueError("camera must be an object")
    if ("parallel_scale" in data) == ("view_angle" in data):
        raise ValueError("camera requires either parallel_scale or view_angle")
    cls = Camera if "parallel_scale" in data else PerspectiveCamera
    _check_keys(cls, data)
    for field in fields(cls):
        if field.name not in data:
            raise ValueError(f"camera requires {field.name}")
    return cls(**data)


@dataclass(frozen=True, slots=True)
class LayerCut:
    """A plane across an axis of the data. The layers on one side of it are kept."""

    axis: str
    at: float
    keep: str

    def __post_init__(self):
        _choice("cut axis", self.axis, ("x", "y", "z"))
        object.__setattr__(self, "at", _number("cut at", self.at))
        _choice("cut keep", self.keep, ("below", "above"))


def _cut(data):
    if data == "none":
        return data
    if not isinstance(data, dict):
        raise ValueError('cut must be an object or "none"')
    _check_keys(LayerCut, data)
    for field in fields(LayerCut):
        if field.name not in data:
            raise ValueError(f"cut requires {field.name}")
    return LayerCut(**data)


@dataclass(frozen=True, slots=True)
class RenderRequest:
    """Checked settings of one run. None keeps what the preset does.

    Names shared with RenderSpec have the same meaning. Colors are display colors.
    """

    schema_version: int
    cache: Path
    preset: str
    width: int
    height: int
    output: Path
    first: int
    last: int
    kind: str | None = None
    camera: Camera | PerspectiveCamera | None = None
    direction: str | None = None
    cut: LayerCut | str | None = None
    scalar_range: tuple[float, float] | None = None
    colors: tuple | None = None
    palette: str | None = None
    missing_color: tuple[float, float, float] | None = None
    background: tuple[float, float, float] | None = None
    title: str | None = None
    exposure: float | None = None
    light: float | None = None
    line_width: float | None = None
    line_color: tuple[float, float, float] | None = None
    legend: str | None = None
    video: bool | None = None
    fps: int | None = None

    def __post_init__(self):
        def put(name, value):
            object.__setattr__(self, name, value)

        if type(self.schema_version) is not int or self.schema_version != 1:
            raise ValueError("RenderRequest requires schema_version 1")
        put("cache", _folder("cache", self.cache))
        put("output", _folder("output", self.output))
        _choice("preset", self.preset, ("overview", "layers", "custom"))
        if self.preset != "custom":
            if self.kind is not None:
                raise ValueError("kind applies only to the custom preset")
            put("kind", self.preset)
        else:
            _choice("kind", self.kind, ("overview", "layers"))
        for name in ("width", "height"):
            _integer(name, getattr(self, name), 16, 8192)
        if self.width * self.height > 33_554_432:
            raise ValueError("image exceeds 33,554,432 pixels")
        for name in ("first", "last"):
            _integer(name, getattr(self, name), 1, _LAST_FRAME)
        if self.first > self.last:
            raise ValueError("first must not exceed last")
        if self.camera is not None:
            put("camera", _camera(self.camera))
            if self.direction is not None:
                raise ValueError("choose either direction or camera")
        if self.direction is not None:
            _choice("direction", self.direction, ("saved", "top", "front"))
        if self.cut is not None:
            if self.kind != "layers":
                raise ValueError("cut applies only to layers, not to a scalar cache")
            put("cut", _cut(self.cut))
        if self.kind == "layers":
            for name in (
                "scalar_range",
                "colors",
                "missing_color",
                "light",
                "line_width",
                "line_color",
                "legend",
            ):
                if getattr(self, name) is not None:
                    raise ValueError(f"{name} applies only to a scalar cache, not to layers")
        if self.scalar_range is not None:
            put("scalar_range", _limits(self.scalar_range))
        if self.palette is not None:
            _choice("palette", self.palette, ("standard", "alternate"))
            if self.colors is not None:
                raise ValueError("choose either palette or colors")
        if self.colors is not None:
            put("colors", _stops(self.colors))
        for name, high in (("light", 1), ("line_width", 20)):
            if getattr(self, name) is not None:
                put(name, _number(name, getattr(self, name)))
                if not 0 <= getattr(self, name) <= high:
                    raise ValueError(f"{name} must be in [0, {high}]")
        if self.line_color is not None and not self.line_width:
            raise ValueError("line_color applies only with a line_width")
        if self.legend is not None:
            _choice("legend", self.legend, ("over", "below"))
        for name in ("missing_color", "background", "line_color"):
            if getattr(self, name) is not None:
                put(name, _color(name, getattr(self, name)))
        if self.title is not None and (
            type(self.title) is not str
            or not 1 <= len(self.title.strip()) <= len(self.title) <= 100
            or not self.title.isprintable()
        ):
            raise ValueError("title must be one line of 1 to 100 printable characters")
        if self.exposure is not None:
            put("exposure", _number("exposure", self.exposure))
            if not -8 <= self.exposure <= 8:
                raise ValueError("exposure must be in [-8, 8]")
        if self.video is not None and type(self.video) is not bool:
            raise ValueError("video must be a boolean")
        if self.video and (self.width % 2 or self.height % 2):
            raise ValueError("video requires even width and height for H.264")
        if self.fps is not None:
            _integer("fps", self.fps, 1, 240)
            if not self.video:
                raise ValueError("fps applies only to a video")

    @classmethod
    def from_dict(cls, data):
        """Load a JSON object. An optional key set to null counts as left out."""
        _check_keys(cls, data)
        for field in fields(cls):
            if field.default is MISSING and field.name not in data:
                raise ValueError(f"RenderRequest requires {field.name}")
        return cls(**data)


def emit(event, **values):
    # Blender may have written part of a line, so each message starts a new one.
    with _output_lock:
        os.write(1, f"\n{PREFIX}{json.dumps(dict(event=event, **values))}\n".encode())


def leave(staging, blender_temp, message, code):
    """Remove staged files, report an error and end Blender at once."""
    # Keep the lock: no other thread must report anything after this.
    _output_lock.acquire()
    for _ in range(20):  # Blender may still be creating a file in there.
        shutil.rmtree(staging, ignore_errors=True)
        if not staging.exists():
            break
        time.sleep(0.05)
    shutil.rmtree(blender_temp, ignore_errors=True)
    line = json.dumps(dict(event="error", message=message))
    try:
        os.write(1, f"\n{PREFIX}{line}\n".encode())
    finally:
        os._exit(code)


def stop_on_sigterm(staging, blender_temp):
    """End at once on SIGTERM, also in the middle of a picture, without leaving staged files.

    Python runs signal handlers only between two bytecodes, which can be a whole
    picture away. The wakeup descriptor is written immediately and wakes a thread.
    Windows ends a program without this signal, and its Python has no
    os.set_blocking before version 3.12.
    """
    if sys.platform == "win32":
        return
    reader, writer = os.pipe()
    os.set_blocking(writer, False)

    def wait():
        os.read(reader, 1)
        leave(staging, blender_temp, "Stopped by SIGTERM", 128 + signal.SIGTERM)

    threading.Thread(target=wait, daemon=True).start()
    signal.signal(signal.SIGTERM, lambda *_: None)
    signal.set_wakeup_fd(writer, warn_on_full_buffer=False)


def place_camera(camera, view, aspect, strip=0):
    """Move a preset camera and refit its caption and colorbar to the new view.

    The view fills the picture above a strip at the bottom, a part of the height.
    """
    from mathutils import Matrix, Vector

    data = camera.data
    position, target = Vector(view.position), Vector(view.target)
    distance = (target - position).length
    forward = (target - position).normalized()
    right = forward.cross(Vector(view.up).normalized()).normalized()
    axes = Matrix((right, right.cross(forward), -forward)).transposed()
    camera.matrix_world = Matrix.Translation(position) @ axes.to_4x4()

    # The presets place annotations for a 4:3 picture that is ortho_scale wide.
    staged = data.ortho_scale
    data.clip_end = staged * 100 + distance
    # In front of the model, yet far enough for single precision.
    depth = max(distance * 0.02, data.clip_start * 2)
    data.sensor_fit = "VERTICAL"
    data.shift_y = -strip / 2
    if isinstance(view, Camera):
        half_height = view.parallel_scale / (1 - strip)
        data.type, data.ortho_scale = "ORTHO", 2 * half_height
    else:
        half_height = depth * math.tan(math.radians(view.view_angle) / 2) / (1 - strip)
        data.type, data.angle_y = "PERSP", 2 * math.atan(half_height / depth)
    half_width = half_height * aspect
    scale = min(half_width / (staged / 2), half_height / (staged * 3 / 8))
    caption = next(child for child in camera.children if child.type == "FONT")
    offset = Vector(
        (
            scale * staged / 2 - half_width,
            scale * staged * 3 / 8 - half_height * (1 + strip),
            -scale * caption.location.z - depth,
        )
    )
    for child in camera.children:
        child.matrix_parent_inverse = Matrix.Translation(offset) @ Matrix.Scale(scale, 4)
        child.visible_shadow = child.visible_volume_scatter = False


def preset_view(camera):
    """The view of a scalar preset at 4:3, which is as high as three quarters of its width."""
    axes = camera.matrix_world.to_3x3()
    position = camera.matrix_world.translation
    target = position - axes.col[2] * camera.data.ortho_scale
    return Camera(*map(tuple, (position, target, axes.col[1])), camera.data.ortho_scale * 3 / 8)


def set_background(scene, rgb, linear):
    """Show a color behind the model without changing the light that falls on it."""
    import bpy

    world = scene.world or bpy.data.worlds.new("NW World")
    scene.world = world
    old = world.node_tree.nodes.get("Background") if world.use_nodes else None
    ambient = tuple(old.inputs["Color"].default_value) if old else (*world.color, 1)
    world.use_nodes = True
    nodes, links = world.node_tree.nodes, world.node_tree.links
    nodes.clear()
    mix = nodes.new("ShaderNodeMixShader")
    links.new(nodes.new("ShaderNodeLightPath").outputs["Is Camera Ray"], mix.inputs[0])
    for i, color in enumerate((ambient, (*linear(rgb), 1)), 1):
        shader = nodes.new("ShaderNodeBackground")
        shader.inputs["Color"].default_value = color
        links.new(shader.outputs[0], mix.inputs[i])
    links.new(mix.outputs[0], nodes.new("ShaderNodeOutputWorld").inputs["Surface"])
    # Same rule as the offscreen renderer: black text on a light background.
    if sum(c * w for c, w in zip(rgb, (0.299, 0.587, 0.114))) > 0.5:
        for obj in scene.objects:
            if obj.type == "FONT":
                for node in obj.active_material.node_tree.nodes:
                    if node.type == "EMISSION":
                        node.inputs["Color"].default_value = (0, 0, 0, 1)


def set_layer_title(scene, title):
    # The layer legend is sized by the length of its first line.
    def size(line):
        return min(0.019, 0.90 / len(line))

    captions = [obj for obj in scene.objects if obj.type == "FONT"]
    old, *rest = captions[0].data.body.split("\n")
    for obj in captions:
        obj.scale *= size(title) / size(old)
    captions[0].data.body = "\n".join([title, *rest])


def stage(request):
    """Apply the preset in a new scene, then the settings that it does not have."""
    import bpy

    import numerixweave_viz as addon
    from numerixweave_viz import layer_scene

    metadata = request.cache / ("layers.json" if request.kind == "layers" else "manifest.json")
    if not metadata.is_file():
        raise ValueError(f"No prepared cache for this preset: {metadata} is missing")
    addon.register()
    # The custom preset with its defaults is the named preset at any size.
    p = bpy.context.scene.nw_presentation
    p.preset, p.kind, p.cache = "custom", request.kind, str(request.cache)
    p.width, p.height = request.width, request.height
    p.crop, p.first, p.last = True, request.first, request.last
    p.direction = request.direction or "saved"
    p.palette = request.palette or "standard"
    p.exposure = request.exposure or 0
    p.light, p.line_width = request.light or 0, request.line_width or 0
    p.line_color = request.line_color or (0, 0, 0)
    if request.cut is not None:
        p.axis = "None"  # The cut of the preset has no coordinate.
    bpy.ops.nwv.apply_presentation()
    scene = bpy.context.scene

    if isinstance(request.cut, LayerCut):
        cut = request.cut
        layer_scene.cut_layers(
            scene, "xyz".index(cut.axis), at=cut.at, keep_above=cut.keep == "above"
        )
    if request.scalar_range is not None:
        scene["nw_range"] = request.scalar_range
    if request.colors is not None:
        scene["nw_colors"] = [float(v) for stop in request.colors for v in stop]
    if request.missing_color is not None:
        scene["nw_missing"] = request.missing_color
    if request.title is not None:
        if request.kind == "layers":
            if scene["nw_frame_captions"]:
                raise ValueError("title cannot be used with a layer cache that has captions")
            set_layer_title(scene, request.title)
        else:
            scene["nw_title"] = request.title
    if request.background is not None:
        # Layers keep Blender's default AgX view, which darkens white to a gray.
        scene.view_settings.view_transform = "Standard"
        set_background(scene, request.background, addon.linear)
    exact = (request.colors, request.missing_color, request.background, request.line_color)
    if any(c is not None for c in exact):
        # Dithering adds noise of one 8-bit level to colors that were asked for exactly.
        scene.render.dither_intensity = 0
    view, strip = request.camera, 0
    if request.legend == "below":
        strip = LEGEND_STRIP
        view = view or preset_view(scene.camera)
    if view is not None:
        for camera in [obj for obj in scene.objects if obj.type == "CAMERA"]:
            place_camera(camera, view, request.width / request.height, strip)
    return scene


def write_pngs(scene, request, staging):
    from numerixweave_viz.presentation import render_png

    scene.render.image_settings.file_format = "PNG"
    for index, frame in enumerate(range(request.first, request.last + 1), 1):
        target = request.output / f"frame-{frame:06d}.png"
        render_png(scene, frame, staging / "render.png", target)
        emit("picture", index=index, frame=frame, file=str(target))


def write_video(scene, request, staging, target):
    import bpy

    from numerixweave_viz.presentation import check_frame

    settings = scene.render.image_settings
    if hasattr(settings, "media_type"):  # Blender 5 separates images from videos.
        settings.media_type = "VIDEO"
    settings.file_format = "FFMPEG"
    settings.color_mode = "RGB"
    ffmpeg = scene.render.ffmpeg
    ffmpeg.format, ffmpeg.codec, ffmpeg.audio_codec = "MPEG4", "H264", "NONE"
    ffmpeg.constant_rate_factor = "HIGH"
    scene.render.fps, scene.render.fps_base = request.fps or 24, 1
    staged = staging / "render.mp4"
    scene.render.filepath = str(staged)
    written = []

    def loaded(*_):
        # Blender prints exceptions of a handler and draws all remaining frames,
        # so end here.
        try:
            check_frame(scene)
        except ValueError as exc:
            leave(staging, bpy.app.tempdir, str(exc), 1)

    def picture(*_):
        written.append(scene.frame_current)
        emit("picture", index=len(written), frame=scene.frame_current)

    # The add-on loads a frame in its own handler, which was added before this one.
    bpy.app.handlers.frame_change_post.append(loaded)
    bpy.app.handlers.render_write.append(picture)
    try:
        finished = bpy.ops.render.render(animation=True) == {"FINISHED"}
    finally:
        bpy.app.handlers.render_write.remove(picture)
        bpy.app.handlers.frame_change_post.remove(loaded)
    if (
        not finished
        or written != list(range(request.first, request.last + 1))
        or not staged.is_file()
        or not staged.stat().st_size
    ):
        raise ValueError("Blender could not write the H.264 video")
    target.hardlink_to(staged)


def run(arguments):
    import bpy

    if len(arguments) != 1:
        raise ValueError("Expected one request file after --")
    try:
        data = json.loads(Path(arguments[0]).read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ValueError(f"The request is not valid JSON: {exc}") from exc
    request = RenderRequest.from_dict(data)
    staging = request.output / f".nw-render-{uuid4().hex}"
    stop_on_sigterm(staging, bpy.app.tempdir)

    count = request.last - request.first + 1
    video = request.output / "animation.mp4"
    targets = (
        [video]
        if request.video
        else [
            request.output / f"frame-{frame:06d}.png"
            for frame in range(request.first, request.last + 1)
        ]
    )
    for target in targets:
        if os.path.lexists(target):
            raise FileExistsError(f"Output already exists: {target}")
    scene = stage(request)
    request.output.mkdir(parents=True, exist_ok=True)
    try:
        staging.mkdir()
        emit("started", pictures=count)
        if request.video:
            write_video(scene, request, staging, video)
        else:
            write_pngs(scene, request, staging)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    emit("done", pictures=count, output=str(video if request.video else request.output))


def main():
    try:
        run(sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else [])
    except Exception as exc:
        traceback.print_exc()
        # Operators prefix the text of their own report.
        emit("error", message=str(exc).strip().removeprefix("Error: ") or type(exc).__name__)
        sys.exit(1)


if __name__ == "__main__":
    main()
