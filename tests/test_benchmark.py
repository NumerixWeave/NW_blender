# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Benchmark timing and pixel checks, with opt-in GL integration coverage."""

import json
import os
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import vtk

from nw_render import RenderSpec
from nw_render.benchmark import make_case, run_benchmark
from nw_render.cache import _mesh, _volume


class CaseTests(unittest.TestCase):
    def test_reproducible_changing_frames_match_cache_contract(self):
        for kind, validate, key in (("surface", _mesh, "values"), ("volume", _volume, "volume")):
            case = make_case(kind, 16)
            frame = case.load_frame(0)
            validate(frame, case.manifest, case.manifest["frames"][0])
            np.testing.assert_array_equal(frame[key], make_case(kind, 16).load_frame(0)[key])
            self.assertFalse(np.array_equal(frame[key], case.load_frame(1)[key]))
            if kind == "volume":
                self.assertEqual(len(np.unique(frame["spacing"])), 3)
                self.assertEqual(np.unique(frame["mask"]).size, 2)
            else:
                self.assertEqual(len(frame["triangles"]), 450)
                self.assertGreater(np.ptp(frame["values"]), 1)


class BenchmarkTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.directory = Path(scratch.name)
        self.spec = RenderSpec(width=2, height=1, caption=False, legend=False)
        self.case = make_case("surface", 16)
        self.clock = self.opened = self.closed = 0
        self.checked = []
        self.color = lambda index: 1 + index

    @contextmanager
    def session(self):
        self.opened += 1
        self.clock += 2
        window = SimpleNamespace(created=1, active=True)
        window.GetContextCreationTime = lambda: window.created

        def render(manifest, frame, spec, path):
            self.clock += 10 + spec.frame
            image = vtk.vtkImageData()
            image.SetDimensions(2, 1, 1)
            image.AllocateScalars(vtk.VTK_UNSIGNED_CHAR, 3)
            image.GetPointData().GetScalars().Fill(0)
            image.SetScalarComponentFromDouble(0, 0, 0, 0, self.color(spec.frame))
            writer = vtk.vtkPNGWriter()
            writer.SetInputData(image)
            writer.SetFileName(str(path))
            writer.Write()

        try:
            yield SimpleNamespace(window=window, render_png=render)
        finally:
            self.clock += 3
            window.active = False
            self.closed += 1

    def check(self, window):
        self.assertTrue(window.active)
        self.checked.append(window)
        self.clock += 1000  # Verification must not appear in reported frame times.

    def measure(self, frames=2, warmup=0, check=None):
        def load(index):
            self.clock += 1
            return {}

        with (
            patch("nw_render.vtk_backend.RenderSession", self.session),
            patch("nw_render.benchmark._now_ms", lambda: self.clock),
            patch.object(self.case, "load_frame", load),
        ):
            return run_benchmark(
                self.case,
                self.spec,
                self.directory,
                frames=frames,
                warmup=warmup,
                check_window=check or self.check,
            )

    def test_cold_and_warmup_excluded_and_saved_indices_cycle(self):
        report = self.measure(frames=9, warmup=2)
        json.dumps(report, allow_nan=False)
        self.assertEqual((self.opened, self.closed, len(self.checked)), (13, 13, 24))
        self.assertEqual(len({id(w) for w in self.checked[:12]}), 12)
        self.assertTrue(all(w is self.checked[-1] for w in self.checked[12:]))
        self.assertEqual(report["pixels_verified"], 9)
        fresh, reuse = report["fresh"], report["persistent"]
        self.assertEqual(fresh["cold_ms"], 16)
        self.assertEqual(reuse["cold_ms"], 13)
        self.assertEqual((fresh["setup_ms"], fresh["teardown_ms"]), (24, 36))
        self.assertEqual((reuse["setup_ms"], reuse["teardown_ms"]), (2, 3))
        for route in (fresh, reuse):
            self.assertEqual([s["index"] for s in route["samples"]], [*range(8), 0])
            self.assertEqual(route["load_ms"]["total"], 9)
            self.assertEqual(route["render_ms"]["median"], 13)
            self.assertAlmostEqual(route["render_ms"]["p95"], 16.6)
        self.assertEqual(fresh["wall_ms"]["total"], 172)
        self.assertEqual(reuse["fps"], 9000 / 127)
        self.assertAlmostEqual(report["speedup"], 172 / 127)
        self.assertFalse(list(self.directory.iterdir()))

    def test_middle_frame_mismatch_closes_live_session(self):
        self.color = lambda index: 2 if self.opened == 5 and index == 1 else 1
        with self.assertRaisesRegex(RuntimeError, "RGB mismatch.*snapshot 1"):
            self.measure(frames=3)
        self.assertEqual(self.closed, self.opened)
        self.assertFalse(list(self.directory.iterdir()))

    def test_context_recreation_and_failed_window_check_abort(self):
        def recreate(window):
            window.created += 1

        with self.assertRaisesRegex(RuntimeError, "GL context changed"):
            self.measure(check=recreate)

        def reject(window):
            raise RuntimeError("wrong renderer")

        with self.assertRaisesRegex(RuntimeError, "wrong renderer"):
            self.measure(check=reject)
        self.assertEqual(self.closed, self.opened)

    def test_only_synthetic_cases_require_visible_changing_pixels(self):
        self.color = lambda index: 1
        with self.assertRaisesRegex(RuntimeError, "identical pixels"):
            self.measure()
        self.color = lambda index: 0
        with self.assertRaisesRegex(RuntimeError, "Uniform synthetic"):
            self.measure()
        self.case = SimpleNamespace(manifest={"frames": [{}]}, load_frame=None)
        self.assertEqual(self.measure()["pixels_verified"], 2)

    @unittest.skipUnless(os.environ.get("NW_TEST_OFFSCREEN") == "1", "Needs offscreen OpenGL")
    def test_real_sessions_match_on_mesh_and_masked_grid(self):
        spec = RenderSpec(width=96, height=72, caption=False, legend=False)
        for kind in ("surface", "volume"):
            report = run_benchmark(
                make_case(kind, 16),
                spec,
                self.directory,
                frames=3,
                warmup=1,
                check_window=lambda w: self.assertTrue(w.GetContextCreationTime()),
            )
            self.assertEqual(report["pixels_verified"], 3)
