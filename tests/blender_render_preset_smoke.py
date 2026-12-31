# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Start render_preset.py as another program does and read its pictures back.

Run under factory-startup Blender. The caches are written here, so no worker is
needed. A folder given after -- keeps the pictures for a look at them.
"""

import json
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import bpy
import numpy as np

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
import numerixweave_viz as addon

PREFIX = "NW_RENDER "
RED, GREEN, BLUE = (200, 30, 40), (20, 160, 90), (30, 60, 210)
GRAY, PAPER, INK = (128, 128, 128), (240, 235, 225), (250, 250, 20)


def unit(rgb):
    return [c / 255 for c in rgb]


def scalar_cache(folder, mode="surface", count=2):
    """Three unit squares in the plane z = 0 with values 0, 0.5 and 1.

    After the first frame the middle square has no number and the last moves up.
    """
    folder.mkdir()
    frames = []
    for i in range(count):
        vertices, triangles, values = [], [], []
        for j, value in enumerate((0, 0.5, 1)):
            y = min(i, 1) if j == 2 else 0
            n = len(vertices)
            vertices += [(j, y, 0), (j + 1, y, 0), (j + 1, y + 1, 0), (j, y + 1, 0)]
            triangles += [(n, n + 1, n + 2), (n, n + 2, n + 3)]
            values += [[np.nan if i and j == 1 else value] * 3] * 2
        np.savez(
            folder / f"{i}.npz",
            vertices=np.array(vertices, float),
            triangles=np.array(triangles),
            values=np.array(values, np.float32),
        )
        frames.append({"file": f"{i}.npz"})
    manifest = dict(
        schema_version=1,
        mode=mode,
        association="CELL",
        field="level",
        component="0",
        range=[0, 1],
        bounds=[0, 3, 0, 2, 0, 0],
        frames=frames,
        times=list(range(count)),
        iso_value=0,
    )
    (folder / "manifest.json").write_text(json.dumps(manifest))


def box_cache(folder, edges):
    """A 2 x 1 x 1 box in shades by axis: 0 on the x faces, 0.5 on y, 1 on z.

    Every square has its own four vertices and is two triangles. The second frame
    lists the corners the other way round, so its normals point inward.
    """
    folder.mkdir()
    vertices, values, triangles = [], [], []
    for axis in range(3):
        for end in (0, 1):
            square = np.insert([(0, 0), (1, 0), (1, 1), (0, 1)], axis, end, axis=1)
            n = len(vertices)
            vertices += list(square * [2, 1, 1])
            triangles += [(n, n + 1, n + 2), (n + 2, n + 3, n)]
            values += [[axis / 2] * 3] * 2
    # The third side of both triangles is the diagonal of the square.
    for i, order in enumerate(([0, 1, 2], [1, 0, 2])):
        np.savez(
            folder / f"{i}.npz",
            vertices=np.array(vertices, float),
            triangles=np.array(triangles)[:, order],
            values=np.array(values, np.float32),
            element_edges=np.tile(edges if i == 0 else edges[[0, 2, 1]], (12, 1)),
        )
    manifest = json.loads((folder.parent / "scalar" / "manifest.json").read_text())
    manifest["bounds"] = [0, 2, 0, 1, 0, 1]
    (folder / "manifest.json").write_text(json.dumps(manifest))


def volume_cache(folder):
    folder.mkdir()
    np.savez(
        folder / "0.npz",
        volume=np.linspace(0, 1, 8),
        mask=np.ones(8),
        dimensions=[2, 2, 2],
        bounds=np.array([0, 2, 0, 2, 0, 2.0]),
    )
    manifest = dict(
        mode="volume",
        association="CELL",
        field="level",
        component="0",
        range=[0, 1],
        bounds=[0, 2, 0, 2, 0, 2],
        frames=[{"file": "0.npz"}],
        times=[0],
    )
    (folder / "manifest.json").write_text(json.dumps(manifest))


def layer_cache(folder, captions=None):
    """Two unit cubes. With captions there is a frame for each, with the outline of a larger box."""
    folder.mkdir()
    corners = np.array([(x, y, z) for x in (0, 1) for y in (0, 1) for z in (0, 1)], float)
    faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    empty = dict(overlap_points=np.zeros((0, 3)), overlap_faces=np.zeros((0, 4), int))
    count = len(captions or [None])
    if captions:
        near = [(i, j) for i in range(8) for j in range(i) if bin(i ^ j).count("1") == 1]
        box = corners * [4.5, 2, 2] - [1, 0.5, 0.5]
        empty |= dict(outline_points=box, outline_lines=np.array(near))
    for i in range(count):
        np.savez(
            folder / f"{i}.npz",
            points0=corners,
            faces0=faces,
            points1=corners + np.array([1.5, 0, 0]),
            faces1=faces,
            **empty,
        )
    meta = dict(
        reducer="cell nodal mean",
        fields=["A", "B"],
        frames=[
            dict(file=f"{i}.npz", frame=i + 1, time=i, counts=[1, 1], overlap=0)
            for i in range(count)
        ],
        regions=[dict(frame=1, time=0, center=[1.25, 0.5, 0.5], extent=4)],
    )
    for frame, caption in zip(meta["frames"], captions or []):
        frame["caption"] = caption
    (folder / "layers.json").write_text(json.dumps(meta))


def command(request):
    file = folder / "request.json"
    file.write_text(json.dumps(request))
    blender = [bpy.app.binary_path, "-t", "4", "-b", "--factory-startup"]
    script = ["--python-exit-code", "1", "--python", str(root / "render_preset.py")]
    return [*blender, *script, "--", str(file)]


def messages(text):
    return [json.loads(l[len(PREFIX) :]) for l in text.splitlines() if l.startswith(PREFIX)]


def request(name, **changes):
    base = dict(schema_version=1, cache=str(folder / "scalar"), preset="overview")
    base.update(width=320, height=240, output=str(pictures / name), first=1, last=1)
    return base | changes


def draw(name, **changes):
    asked = request(name, **changes)
    result = subprocess.run(command(asked), capture_output=True, text=True)
    events = messages(result.stdout)
    assert result.returncode == 0, result.stdout + result.stderr
    count = asked["last"] - asked["first"] + 1
    kinds = [e["event"] for e in events]
    assert kinds == ["started", *["picture"] * count, "done"], events
    assert events[0]["pictures"] == events[-1]["pictures"] == count
    output = Path(asked["output"])
    if asked.get("video"):
        files = [output / "animation.mp4"]
        assert events[-1]["output"] == str(files[0])
    else:
        files = [Path(e["file"]) for e in events[1:-1]]
        numbers = range(asked["first"], asked["last"] + 1)
        assert files == [output / f"frame-{n:06d}.png" for n in numbers]
    assert sorted(output.iterdir()) == files, "Staged files were left behind"
    return files


def fails(name, text, **changes):
    result = subprocess.run(command(request(name, **changes)), capture_output=True, text=True)
    events = messages(result.stdout)
    assert result.returncode == 1 and events[-1]["event"] == "error", (events, result.returncode)
    assert text in events[-1]["message"], events
    assert not any(e["event"] == "done" for e in events)
    return events, result.stdout


def pixels(file):
    """Rows from the top, as stored in the file."""
    image = bpy.data.images.load(str(file), check_existing=False)
    w, h = image.size
    data = np.empty(w * h * 4, np.float32)
    image.pixels.foreach_get(data)
    bpy.data.images.remove(image)
    return np.rint(data.reshape(h, w, 4)[::-1, :, :3] * 255).astype(int)


def near(actual, expected, tolerance=1):
    assert np.abs(np.subtract(actual, expected)).max() <= tolerance, (actual, expected)


def linear(rgb):
    return addon.linear(np.asarray(rgb) / 255)


def projector(camera, width, height):
    """Pixel (row, column) of a point under a camera of a request."""
    position, target, up = (np.array(camera[k], float) for k in ("position", "target", "up"))
    forward = (target - position) / np.linalg.norm(target - position)
    right = np.cross(forward, up) / np.linalg.norm(np.cross(forward, up))

    def pixel(point):
        x, y, z = np.array([right, np.cross(right, forward), forward]) @ (point - position)
        half = camera.get("parallel_scale") or z * np.tan(np.radians(camera["view_angle"]) / 2)
        scale = height / 2 / half
        return int(height / 2 - y * scale), int(width / 2 + x * scale)

    return pixel


def addon_picture(name, cache, preset):
    p = bpy.context.scene.nw_presentation
    p.preset, p.cache = preset, str(cache)
    assert bpy.ops.nwv.apply_presentation() == {"FINISHED"}
    bpy.context.scene.nw_presentation.folder = str(pictures / name)
    assert bpy.ops.nwv.presentation_render() == {"FINISHED"}
    return pixels(pictures / name / "still-000001.png")


addon.register()
with tempfile.TemporaryDirectory() as tmp:
    folder = Path(tmp).resolve()
    pictures = folder / "pictures"
    if "--" in sys.argv:
        pictures = Path(sys.argv[sys.argv.index("--") + 1]).resolve()
    pictures.mkdir(exist_ok=True)
    scalar_cache(folder / "scalar")
    scalar_cache(folder / "lit", "isosurface")
    volume_cache(folder / "volume")
    layer_cache(folder / "layers")

    # Without the optional settings the pictures are those of the add-on.
    full = dict(width=960, height=720)
    for kind, preset in (("scalar", "overview"), ("lit", "overview"), ("layers", "layers")):
        expected = addon_picture(f"addon-{kind}", folder / kind, preset)
        (file,) = draw(f"plain-{kind}", cache=str(folder / kind), preset=preset, **full)
        np.testing.assert_array_equal(pixels(file), expected)

    # A parallel camera that looks down: 240 rows show 4 units, so one unit is 60 pixels.
    top = dict(position=[1.5, 1, 5], target=[1.5, 1, 0], up=[0, 1, 0])
    look = dict(
        colors=[[0, *unit(RED)], [0.5, *unit(GREEN)], [1, *unit(BLUE)]],
        missing_color=unit(GRAY),
        background=unit(PAPER),
        title="Three squares",
    )
    files = draw("parallel", last=2, camera=dict(top, parallel_scale=2), **look)
    first, second = map(pixels, files)

    def at(image, x, y, scale=60):
        return image[round(120 - (y - 1) * scale), round(160 + (x - 1.5) * scale)]

    for x, color in ((0.5, RED), (1.5, GREEN), (2.5, BLUE)):
        near(at(first, x, 0.5), color)
    near(at(second, 1.5, 0.5), GRAY)
    near(at(second, 2.5, 1.5), BLUE)
    near(at(second, 2.5, 0.5), PAPER)
    near(first[2, 2], PAPER)
    # Edges of the squares are where the scale puts them.
    near(at(first, 0.05, 0.5), RED)
    near(at(first, -0.05, 0.5), PAPER)
    # The caption turns black on a light background and the colorbar shows the end colors.
    # Thin letters at this size blend with the background, so they are only darker.
    assert (first[190:210, 15:100].sum(axis=2) < sum(PAPER) - 100).sum() > 50
    assert first[190:210].max() <= max(PAPER) + 1
    bar = first[int(240 * (1.275 + 1.05) / 2.55)]
    assert any(np.abs(bar - RED).max(axis=1) <= 1) and any(np.abs(bar - BLUE).max(axis=1) <= 1)

    # The same plane under a perspective camera: 2 units are half the height at distance 4.
    angle = float(np.degrees(2 * np.arctan(0.5)))
    camera = dict(top, position=[1.5, 1, 4], view_angle=angle)
    image = pixels(draw("perspective", camera=camera, **look)[0])
    for x, color in ((0.05, RED), (1.5, GREEN), (2.95, BLUE), (-0.05, PAPER), (3.05, PAPER)):
        near(at(image, x, 0.5), color)

    # A range of the colors clips: 0.5 is already the upper end.
    camera = dict(top, parallel_scale=2)
    image = pixels(draw("range", camera=camera, scalar_range=[0, 0.5], **look)[0])
    near(at(image, 1.5, 0.5), BLUE)
    # Equal ends leave no place but the first, also for values above them.
    image = pixels(draw("equal", camera=camera, scalar_range=[0.5, 0.5], **look)[0])
    for x in (0.5, 1.5, 2.5):
        near(at(image, x, 0.5), RED)

    # Wide pictures keep the whole caption when a camera is given.
    draw("wide", width=640, camera=camera)
    draw("tall", width=160, camera=camera)
    draw("volume", cache=str(folder / "volume"), **{k: look[k] for k in ("colors", "background")})
    layer = dict(cache=str(folder / "layers"), preset="layers", title="Two layers")
    draw("layers", camera=dict(top, position=[1, -6, 3], view_angle=40), **layer)
    for name, color in (("white", (255, 255, 255)), ("paper", PAPER)):
        image = pixels(draw(f"layers-{name}", background=unit(color), **layer)[0])
        near(image[2, 2], color)
        near(image[2, -3], color)
        assert (np.abs(image - color).max(axis=2) > 30).sum() > 1000, "The layers are missing"
    draw("custom", preset="custom", kind="overview", palette="alternate", direction="top")

    # A cut at a coordinate, seen from above: 240 rows show 4 units. Orange is red, blue is not.
    down = dict(position=[1.25, 0.5, 6], target=[1.25, 0.5, 0], up=[0, 1, 0], parallel_scale=2)
    layer = dict(cache=str(folder / "layers"), preset="layers", camera=down)
    spot = projector(down, 320, 240)
    places = {(x, y): (x + 0.01, y + 0.01, 0) for x in (0.2, 0.8, 1.7, 2.3) for y in (0.2, 0.8)}
    for name, cut, kept in (
        ("none", "none", lambda x, y: True),
        ("x-below", dict(axis="x", at=1.9, keep="below"), lambda x, y: x < 1.9),
        ("x-above", dict(axis="x", at=0.5, keep="above"), lambda x, y: x > 0.5),
        ("y-below", dict(axis="y", at=0.3, keep="below"), lambda x, y: y < 0.3),
        ("y-above", dict(axis="y", at=0.3, keep="above"), lambda x, y: y > 0.3),
        ("z-above", dict(axis="z", at=2, keep="above"), lambda x, y: False),
    ):
        image = pixels(draw(f"cut-{name}", cut=cut, **layer)[0])
        for (x, y), place in places.items():
            assert (image[spot(place)].max() > 60) == kept(x, y), (name, x, y, image[spot(place)])
    # The cut of the preset is that across y in the middle.
    same = [
        pixels(draw(name, **layer, **more)[0])
        for name, more in (
            ("half", {}),
            ("half-at", dict(cut=dict(axis="y", at=0.5, keep="below"))),
        )
    ]
    np.testing.assert_array_equal(*same)

    # Every frame has its own text, and the outline is not cut.
    texts = ["Step 0\nFirst: above 5 MPa\nSecond: below 2\nBoth: outline", "Step 1\nx\ny\nz"]
    layer_cache(folder / "told", texts)
    told = layer | dict(cache=str(folder / "told"), last=2)
    cut = dict(axis="y", at=0.3, keep="below")
    first, second = map(pixels, draw("told", cut=cut, **told))
    written = [(image[195:, :120].max(axis=2) > 100).sum() for image in (first, second)]
    assert written[0] > 1.5 * written[1] > 30, written
    near(first[:190], second[:190], 3)  # Each frame has its own noise.
    edge = spot((1.25, 1.5, 0.5))
    window = first[edge[0] - 3 : edge[0] + 4, edge[1]]
    assert window.max() > 40 and first[spot((0.5, 0.9, 0))].max() < 20, "The outline is missing"
    fails("refused", "title cannot be used", title="T", **told)
    broken = json.loads((folder / "told" / "layers.json").read_text())
    del broken["frames"][1]["caption"]
    (folder / "told" / "layers.json").write_text(json.dumps(broken))
    fails("refused", "Frame 2 has no caption", **told)

    # The settings for light and lines at zero change nothing.
    expected = pixels(draw("plain")[0])
    np.testing.assert_array_equal(pixels(draw("zero", light=0, line_width=0)[0]), expected)

    # A box seen from its corner (2, 0, 1).
    box_cache(folder / "box", np.array([True, True, False]))
    parallel = dict(position=[4, -4, 3.5], target=[1, 0.5, 0.5], up=[0, 0, 1], parallel_scale=1.4)
    size = dict(width=640, height=480)
    solid = size | dict(cache=str(folder / "box"), colors=look["colors"], background=unit(PAPER))
    faces = {(2, 0.5, 0.5): RED, (1, 0, 0.5): GREEN, (1, 0.5, 1): BLUE}
    at_box = projector(parallel, **size)
    plain = pixels(draw("box", camera=parallel, **solid)[0])
    for center, color in faces.items():
        near(plain[at_box(center)], color)

    # Light takes the same part of each linear channel, at most 70 %, so the hue stays.
    first, second = map(pixels, draw("box-light", camera=parallel, light=1, last=2, **solid))
    kept = []
    for center, color in faces.items():
        shown = first[at_box(center)]
        part = linear(shown).sum() / linear(color).sum()
        near(linear(shown) * 255, linear(color) * part * 255, 1.5)
        kept.append(part)
    assert min(kept) >= 0.3 and max(kept) <= 1 and np.diff(sorted(kept)).min() > 0.05, kept
    # The order of the corners does not matter. The caption below shows another time.
    np.testing.assert_array_equal(first[:390], second[:390])
    bar = round(480 * (1.275 + 1.05) / 2.55)
    np.testing.assert_array_equal(first[bar], plain[bar])

    # Half of the light takes half as much.
    half = pixels(draw("box-half-light", camera=parallel, light=0.5, **solid)[0])
    for (center, color), part in zip(faces.items(), kept):
        near(linear(half[at_box(center)]) * 255, linear(color) * (1 + part) / 2 * 255, 1.5)

    # In the preset's own view the faces of a box of one color stay apart, the top brightest.
    radius = 1.5**0.5
    middle = np.array([1, 0.5, 0.5])
    preset = dict(position=middle + np.array([1.4, -1.8, 1.3]) * radius, target=middle)
    at_preset = projector(preset | dict(up=[0, 0, 1], parallel_scale=radius * 1.275), **size)
    one = solid | dict(colors=[[0, 0.9, 0.9, 0.9], [1, 0, 0, 0]], scalar_range=[5, 6])
    image = pixels(draw("box-one-color", light=0.5, **one)[0])
    top_face, front, right = (
        image[at_preset(p)][0] for p in ((1, 0.5, 1), (1, 0, 0.5), (2, 0.5, 0.5))
    )
    assert top_face >= front + 8 and front >= right + 8, (top_face, front, right)

    # Lines are where the elements end: not on a diagonal and not through the box.
    perspective = {k: parallel[k] for k in ("position", "target", "up")} | dict(view_angle=26)
    lines = dict(line_width=6, line_color=unit(INK), last=2, **solid)
    visible = [(2, 0, 0.5), (2, 0.5, 1), (1, 0, 1), (2, 0.5, 0), (1, 0, 0), (0, 0, 0.5)]
    hidden = [(0, 1, 0.3), (0, 0.4, 0), (1.3, 1, 0)]
    for name, camera in (("parallel", parallel), ("perspective", perspective)):
        spot = projector(camera, **size)
        plain = pixels(draw(f"box-{name}", camera=camera, **solid)[0])
        first, second = map(pixels, draw(f"box-lines-{name}", camera=camera, **lines))
        for middle in visible:
            row, column = spot(middle)
            window = first[row - 3 : row + 4, column - 3 : column + 4]
            assert (np.abs(window - INK).max(axis=2) <= 1).any(), (name, middle)
        for point in [*faces, *hidden]:  # The center of a square is on its diagonal.
            near(first[spot(point)], plain[spot(point)])
        # The upright edge nearest to the camera, across its two faces.
        row, column = spot(visible[0])
        across = np.abs(first[row, column - 20 : column + 20] - INK).max(axis=1)
        assert 5 <= (across <= 60).sum() <= 7, across
        np.testing.assert_array_equal(first[:390], second[:390])

    # With the legend below, the view keeps its shape above a free strip.
    high = projector(parallel, 640, 480 * 0.79)
    image = pixels(draw("box-below", camera=parallel, legend="below", **solid)[0])
    for center, color in faces.items():
        near(image[high(center)], color)
    near(image[380:, 400:], PAPER)
    assert any(
        (np.abs(row - RED).max(axis=1) <= 1).any() and (np.abs(row - BLUE).max(axis=1) <= 1).any()
        for row in image[380:]
    ), "The colorbar is missing"
    caption = image[380:425, 30:180].sum(axis=2) < sum(PAPER) - 100
    assert caption.sum() > 100, "The caption is missing"
    near(image[:380, :165], PAPER)
    draw("box-below-preset", legend="below", light=0.5, line_width=1, **solid)

    fails("refused", "Lines need the array element_edges", line_width=1)

    # A refused preset leaves the shown model alone.
    p = bpy.context.scene.nw_presentation
    p.preset, p.kind, p.cache = "custom", "overview", str(folder / "box")
    p.light, p.line_width = 0.5, 2
    assert bpy.ops.nwv.apply_presentation() == {"FINISHED"}
    scene = bpy.context.scene
    settings, result = scene.nwv, scene.objects["NW Result"]
    shown = result.data
    assert "NW Edge" in shown.attributes
    scene.nw_presentation.cache = str(folder / "scalar")
    try:
        bpy.ops.nwv.apply_presentation()
    except RuntimeError as exc:
        assert "Lines need the array element_edges" in str(exc), exc
    else:
        raise AssertionError("Lines without element_edges were accepted")
    assert settings.ready and not result.hide_render and result.data == shown
    assert Path(settings.cache) == folder / "box" and scene["nw_line_width"] == 2

    # The main panel loads and builds caches without element_edges after a preset with lines.
    addon.worker = lambda *_: None  # The cache to build is already there.
    for operator in (bpy.ops.nwv.load_cache, bpy.ops.nwv.build):
        scene.nw_presentation.cache = str(folder / "box")
        assert bpy.ops.nwv.apply_presentation() == {"FINISHED"}
        settings.cache = str(folder / "scalar")
        assert operator() == {"FINISHED"}
        assert settings.ready and not result.hide_render
        assert result.active_material.name.startswith("NW Scientific")
    box_cache(folder / "numbers", np.array([1, 1, 0]))
    fails("refused", "one boolean per triangle side", cache=str(folder / "numbers"), line_width=1)
    fails("refused", "need a surface or slice", cache=str(folder / "lit"), light=0.5)
    # Without lines the array is not looked at.
    draw("numbers", cache=str(folder / "numbers"))

    (movie,) = draw("video", last=2, video=True, fps=5, camera=camera, **look)
    assert b"avc1" in movie.read_bytes()
    clip = bpy.data.movieclips.load(str(movie))
    assert (clip.frame_duration, *clip.size) == (2, 320, 240) and round(clip.fps) == 5

    before = movie.read_bytes()
    fails("video", "already exists", last=2, video=True)
    assert movie.read_bytes() == before
    before = files[1].read_bytes()
    fails("parallel", "already exists", first=2, last=2)
    assert files[1].read_bytes() == before
    fails("refused", "Unknown RenderRequest key 'zoom'", zoom=2)
    fails("refused", "frames 1 through 2", last=3)
    fails("refused", "manifest.json is missing", cache=str(folder / "absent"))
    assert not (pictures / "refused").exists()

    # A frame that cannot be read ends the run without a video and without drawing the rest.
    scalar_cache(folder / "broken", count=4)
    (folder / "broken" / "1.npz").write_bytes(b"not an archive")
    broken = dict(cache=str(folder / "broken"), last=4, video=True)
    events, log = fails("broken", "Frame load failed", **broken)
    assert [e["event"] for e in events] == ["started", "picture", "error"], events
    assert log.lower().count("append frame") == 1, log
    events, log = fails("broken", "Frame load failed", **broken | dict(first=2))
    assert "append frame" not in log.lower(), log
    assert not list((pictures / "broken").iterdir())

    if sys.platform != "win32":  # Windows ends a program without a signal.
        slow = dict(cache=str(folder / "volume"), width=4096, height=4096)
        for name, video in (("stopped-png", False), ("stopped-video", True)):
            process = subprocess.Popen(
                command(request(name, video=video, **slow)), stdout=subprocess.PIPE, text=True
            )
            lines = []
            for line in process.stdout:
                lines.append(line)
                if '"started"' in line:
                    break
            time.sleep(1)
            begin = time.monotonic()
            process.send_signal(signal.SIGTERM)
            lines += process.communicate(timeout=60)[0].splitlines(keepends=True)
            events = messages("".join(lines))
            assert process.returncode == 128 + signal.SIGTERM, process.returncode
            assert time.monotonic() - begin < 10
            assert [e["event"] for e in events] == ["started", "error"], events
            assert not list((pictures / name).iterdir())
    print("PASS render requests: pictures, cameras, colors, light, lines, video, errors and stop")
addon.unregister()
