# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Worker-to-cache integration, with opt-in hardware or software OpenGL tests."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import vtk
from vtk.util.numpy_support import vtk_to_numpy

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/data/tiprpo_0_6_0/series.pvd"
OFFSCREEN = os.environ.get("NW_TEST_OFFSCREEN") == "1"


def command(*args, success=True):
    result = subprocess.run(
        [sys.executable, *args], cwd=ROOT, text=True, capture_output=True, timeout=90
    )
    if success:
        if result.returncode != 0:
            raise AssertionError(result.stderr)
        return json.loads(result.stdout)
    if result.returncode != 2 or "Traceback" in result.stderr:
        raise AssertionError(
            f"Expected a clean CLI error, got {result.returncode}: {result.stderr}"
        )
    return result.stderr


def pixels(path):
    reader = vtk.vtkPNGReader()
    reader.SetFileName(str(path))
    reader.Update()
    image = reader.GetOutput()
    width, height, _ = image.GetDimensions()
    return vtk_to_numpy(image.GetPointData().GetScalars()).reshape(height, width, 3).copy()


class RenderCLI(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cache = self.root / "cache"
        self.output = self.root / "out/frame.png"
        self.spec = self.root / "view.json"
        self.spec.write_text(
            json.dumps(dict(width=400, height=200, view="+z", caption=False, legend=False)),
            encoding="utf-8",
        )

    def prepare(self, mode, field="level", association="CELL", source=FIXTURE):
        command(
            "prepare_cache.py",
            source,
            "--output",
            self.cache,
            "--field",
            field,
            "--association",
            association,
            "--mode",
            mode,
        )

    def invoke(self, action, *args, success=True):
        return command(
            "-m", "nw_render", action, self.cache, "--spec", self.spec, *args, success=success
        )

    def test_validate_and_refuse_output_conflicts(self):
        self.prepare("surface")
        result = self.invoke("validate", "--all-frames")
        self.assertEqual(result["validated_frames"], 2)
        self.assertEqual(result["range"], [0, 3])
        self.assertEqual(result["spec"]["view"], "+z")
        self.assertEqual(self.invoke("validate", "--frame", "1")["time"], 0.5)
        self.assertIn("outside", self.invoke("validate", "--frame", "2", success=False))
        self.output.parent.mkdir()
        self.output.write_bytes(b"previous")
        error = self.invoke("render", "--output", self.output, success=False)
        self.assertIn("exists", error)
        self.assertEqual(self.output.read_bytes(), b"previous")
        self.spec.write_text('{"typo":2}', encoding="utf-8")
        self.assertIn("typo", self.invoke("validate", success=False))

    def test_volume_validates_without_graphics_context(self):
        self.prepare("volume", source=ROOT / "docs/assets/examples/two-cells.vti")
        self.assertEqual(self.invoke("validate")["mode"], "volume")
        self.assertFalse(self.output.exists())

    @unittest.skipUnless(OFFSCREEN, "Set NW_TEST_OFFSCREEN=1 with a working OpenGL context")
    def test_volume_png_thin_vti_preserves_valid_zero(self):
        self.prepare("volume", source=ROOT / "docs/assets/examples/two-cells.vti")
        settings = json.loads(self.spec.read_text(encoding="utf-8"))
        settings["volume_opacity"] = [1, 1]
        self.spec.write_text(json.dumps(settings), encoding="utf-8")
        self.invoke("render", "--output", self.output)
        image = pixels(self.output)
        np.testing.assert_allclose(image[100, [100, 300]], [[13, 20, 115], [255, 230, 20]], atol=1)

    @unittest.skipUnless(
        OFFSCREEN and shutil.which("ffmpeg") and shutil.which("ffprobe"),
        "Set NW_TEST_OFFSCREEN=1 with FFmpeg, ffprobe and a working OpenGL context",
    )
    def test_mp4_renders_the_saved_surface_frames(self):
        encoders = subprocess.run(["ffmpeg", "-encoders"], capture_output=True, timeout=10)
        if b"libx264 " not in encoders.stdout:
            self.skipTest("Needs FFmpeg with libx264")
        self.prepare("surface")
        output = self.root / "series.mp4"
        result = self.invoke("animate", "--output", output, "--fps", "12")
        self.assertEqual(result["frame_count"], 2)
        probe = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height,codec_name,nb_frames,r_frame_rate",
                "-of",
                "json",
                output,
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
        stream = json.loads(probe.stdout)["streams"][0]
        self.assertEqual(stream["codec_name"], "h264")
        self.assertEqual((stream["width"], stream["height"]), (400, 200))
        self.assertEqual(stream["r_frame_rate"], "12/1")
        self.assertEqual(int(stream["nb_frames"]), 2)

    @unittest.skipUnless(OFFSCREEN, "Set NW_TEST_OFFSCREEN=1 with a working OpenGL context")
    def test_png_preserves_cell_jump_and_series_range(self):
        self.prepare("surface")
        result = self.invoke("render", "--frame", "1", "--output", self.output)
        self.assertEqual(result["time"], 0.5)
        image = pixels(self.output)
        self.assertEqual(image.shape, (200, 400, 3))
        # Frame 1 has [1, 3], with sequence limits [0, 3]. Pixel centers
        # immediately across the interface must hit the second and last anchors.
        np.testing.assert_array_equal(image[100, 199:201], [[13, 140, 191], [255, 230, 20]])

    @unittest.skipUnless(OFFSCREEN, "Set NW_TEST_OFFSCREEN=1 with a working OpenGL context")
    def test_png_point_slice(self):
        self.prepare("slice", field="temperature", association="POINT")
        self.invoke("render", "--output", self.output)
        image = pixels(self.output)
        blue = image[100, 30:370, 2].astype(int)
        self.assertGreater(blue[-1] - blue[0], 25)
        self.assertLessEqual(abs(np.diff(blue)).max(), 1)

    @unittest.skipUnless(OFFSCREEN, "Set NW_TEST_OFFSCREEN=1 with a working OpenGL context")
    def test_annotated_isosurface(self):
        self.prepare("isosurface", field="temperature", association="POINT")
        self.spec.write_text('{"width":640,"height":400,"view":"+x"}', encoding="utf-8")
        self.invoke("render", "--output", self.output)
        image = pixels(self.output)
        background = image[0, 0]
        self.assertFalse(np.array_equal(image[200, 320], background))
        # vtkPNGReader numbers scanlines from the bottom.
        self.assertTrue(np.any(image[:48] != background))
        self.assertTrue(np.any(image[-48:] != background))
