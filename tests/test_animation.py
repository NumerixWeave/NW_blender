# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check animation timing, staging and encoding without an OpenGL context."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import weakref
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from nw_render import RenderSpec
from nw_render.animation import animate


class AnimationTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.output = self.root / "frames"
        self.spec = RenderSpec(width=320, height=320, frame=8, view="+x")
        self.manifest = dict(
            mode="surface",
            association="CELL",
            field="level",
            component="0",
            range=[0, 3],
            frames=[{}, {}, {}],
            times=[2, 2.25, 2.9],
            playback=dict(mode="hold", start_frames=[1, 4, 10], time_per_frame=0.1),
        )
        self.loaded = []
        self.cache = SimpleNamespace(manifest=self.manifest, load_frame=self.load)
        self.events = []
        self.backend = SimpleNamespace(RenderSession=self.session, render_png=self.render)
        modules = patch.dict(sys.modules, {"nw_render.vtk_backend": self.backend})
        modules.start()
        self.addCleanup(modules.stop)

    @contextmanager
    def session(self):
        self.events.append("start")
        try:
            yield self.backend
        finally:
            self.events.append("stop")

    def load(self, index):
        self.loaded.append(index)
        return index

    def render(self, manifest, frame, spec, path):
        self.events.append(frame)
        self.assertIs(manifest, self.manifest)
        self.assertEqual(spec, replace(self.spec, frame=frame))
        path.write_bytes(bytes([frame]))

    def test_holds_and_timeline(self):
        report = animate(self.cache, self.spec, self.output, fps=20)
        self.assertEqual(self.loaded, [0, 1, 2])
        self.assertEqual(self.events, ["start", 0, 1, 2, "stop"])
        self.assertEqual(report["snapshot_count"], 3)
        self.assertEqual(report["frame_count"], 10)
        self.assertEqual(report["duration_seconds"], 0.5)
        self.assertEqual(report["spec"], replace(self.spec, frame=0).to_dict())
        timeline = json.loads((self.output / "timeline.json").read_text(encoding="utf-8"))
        self.assertEqual(
            timeline.pop("frames"),
            [
                dict(source_index=0, time=2, first_frame=1, hold=3),
                dict(source_index=1, time=2.25, first_frame=4, hold=6),
                dict(source_index=2, time=2.9, first_frame=10, hold=1),
            ],
        )
        self.assertEqual(timeline, report)
        files = sorted(self.output.glob("*.png"))
        self.assertEqual(files[0].name, "frame_000001.png")
        self.assertEqual(files[-1].name, "frame_000010.png")
        self.assertTrue(files[0].samefile(files[2]))
        self.assertEqual([f.read_bytes()[0] for f in files], [0] * 3 + [1] * 6 + [2])

    def test_releases_snapshot_before_loading_next(self):
        class Snapshot:
            pass

        live = weakref.WeakSet()

        def load(index):
            self.assertEqual(len(live), 0)
            frame = Snapshot()
            live.add(frame)
            return frame

        self.cache.load_frame = load
        self.backend.render_png = lambda *args: args[-1].write_bytes(b"png")
        animate(self.cache, self.spec, self.output)
        self.assertEqual(len(live), 0)

    def test_trim_keeps_whole_held_snapshot(self):
        report = animate(self.cache, self.spec, self.output, start=1, stop=2)
        self.assertEqual(self.loaded, [1])
        self.assertEqual(report["frame_count"], 6)
        self.assertEqual((self.output / "frame_000001.png").read_bytes(), bytes([1]))
        self.assertTrue((self.output / "frame_000006.png").exists())

    def test_saved_snapshots_ignore_holds_and_auto_without_schedule(self):
        report = animate(self.cache, self.spec, self.output, timing="snapshots")
        self.assertEqual(report["frame_count"], 3)
        del self.manifest["playback"]
        report = animate(self.cache, self.spec, self.root / "auto")
        self.assertEqual(report["frame_count"], 3)

    def test_invalid_selection_and_schedule_precede_rendering(self):
        for options in (
            dict(start=-1),
            dict(start=True),
            dict(stop=1.5),
            dict(stop=4),
            dict(start=1, stop=1),
            dict(fps=False),
            dict(fps=0),
            dict(fps=241),
            dict(timing="linear"),
        ):
            with self.subTest(options=options), self.assertRaises(ValueError):
                animate(self.cache, self.spec, self.output, **options)
        for playback in (
            None,
            {},
            dict(start_frames=[1, 2, 3], mode="linear"),
            dict(start_frames=[1, 2, 3], time_per_frame=float("inf")),
            dict(start_frames=[1, 3, 10], time_per_frame=0.1),
            dict(start_frames=[1, 2]),
            dict(start_frames=[0, 1, 2]),
            dict(start_frames=[1, 3, 3]),
            dict(start_frames=[True, 2, 3]),
            dict(start_frames=[1, 2, 3.0]),
            dict(start_frames=[1, 2, 1_048_575]),
        ):
            self.manifest["playback"] = playback
            with self.subTest(playback=playback), self.assertRaisesRegex(ValueError, "playback"):
                animate(self.cache, self.spec, self.output, stop=1)
        self.assertEqual(self.loaded, [])
        self.assertFalse(self.output.exists())

    def test_render_error_cleans_staged_sequence(self):
        def render(manifest, frame, spec, path):
            self.render(manifest, frame, spec, path)
            if frame == 1:
                raise RuntimeError("Render failed")

        self.backend.render_png = render
        with self.assertRaisesRegex(RuntimeError, "Render failed"):
            animate(self.cache, self.spec, self.output)
        self.assertEqual(self.events, ["start", 0, 1, "stop"])
        self.assertEqual(self.loaded, [0, 1])
        self.assertEqual(list(self.root.iterdir()), [])

    def test_no_clobber_even_if_empty_directory_appears_during_render(self):
        def render(manifest, frame, spec, path):
            self.output.mkdir()
            self.render(manifest, frame, spec, path)

        self.backend.render_png = render
        with self.assertRaises(FileExistsError):
            animate(self.cache, self.spec, self.output, stop=1)
        self.assertEqual(list(self.output.iterdir()), [])
        with self.assertRaises(FileExistsError):
            animate(self.cache, self.spec, self.output)
        self.assertEqual(self.loaded, [0])

    def test_output_validation_and_encoder_errors(self):
        movie = self.output.with_suffix(".mp4")
        for name in ("clip.mov", "frames\x00suffix"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "output path"):
                animate(self.cache, self.spec, self.root / name)
        with self.assertRaisesRegex(ValueError, "even"):
            animate(self.cache, replace(self.spec, height=321), movie)
        with patch("shutil.which", return_value=None), self.assertRaisesRegex(RuntimeError, "PATH"):
            animate(self.cache, self.spec, movie)
        self.assertEqual(self.loaded, [])
        with (
            patch("shutil.which", return_value="ffmpeg"),
            patch("subprocess.run", return_value=SimpleNamespace(returncode=1)),
            self.assertRaisesRegex(RuntimeError, "libx264"),
        ):
            animate(self.cache, self.spec, movie)
        self.assertEqual(list(self.root.iterdir()), [])
        movie.write_bytes(b"existing")
        with self.assertRaises(FileExistsError):
            animate(self.cache, self.spec, movie)
        self.assertEqual(movie.read_bytes(), b"existing")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Needs FFmpeg tools")
    def test_real_h264_frame_count_and_rate(self):
        encoders = subprocess.run(["ffmpeg", "-encoders"], capture_output=True, timeout=10)
        if b"libx264 " not in encoders.stdout:
            self.skipTest("Needs FFmpeg with libx264")
        sample = Path(__file__).resolve().parents[1] / "docs/assets/gallery/vtu_point_frame1.png"
        self.backend.render_png = lambda *args: shutil.copyfile(sample, args[-1])
        movie = self.root / "a %d path" / "clip.mp4"
        animate(self.cache, self.spec, movie, fps=25)
        self.assertEqual(self.loaded, [0, 1, 2])
        result = subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_streams", "-of", "json", movie], timeout=15
        )
        stream = json.loads(result)["streams"][0]
        self.assertEqual(stream["codec_name"], "h264")
        self.assertEqual(stream["nb_frames"], "10")
        self.assertEqual(stream["avg_frame_rate"], "25/1")
        self.assertEqual(stream["pix_fmt"], "yuv420p")
