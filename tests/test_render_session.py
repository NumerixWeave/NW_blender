# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check offscreen window ownership, frame lifetimes and decoded pixels."""

import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
import vtk
from vtk.util.numpy_support import vtk_to_numpy

from nw_render import vtk_backend
from nw_render.animation import animate
from nw_render.spec import Camera, RenderSpec
from nw_render.vtk_backend import RenderSession, render_png


def pixels(path):
    reader = vtk.vtkPNGReader()
    reader.SetFileName(str(path))
    reader.Update()
    image = reader.GetOutput()
    width, height, _ = image.GetDimensions()
    return vtk_to_numpy(image.GetPointData().GetScalars()).reshape(height, width, 3).copy()


class RenderSessionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.spec = RenderSpec(width=240, height=160, view="+z", caption=False, legend=False)
        self.manifest = dict(
            mode="surface",
            association="CELL",
            field="level",
            component="0",
            bounds=[0, 2, 0, 2, 0, 2],
            range=[0, 7],
            times=[0, 1],
            frames=[{}, {}],
        )
        self.mesh = dict(
            vertices=np.array([[0, 0, 0], [2, 0, 0], [1, 2, 0]]),
            triangles=np.array([[0, 1, 2]]),
            values=np.array([[5, 5, 5]]),
        )

    def test_one_window_per_animation(self):
        cache = SimpleNamespace(manifest=self.manifest, load_frame=lambda index: self.mesh)
        window = Mock()

        def write(active, path, on_error):
            self.assertIs(active, window)
            window.Finalize.assert_not_called()
            path.write_bytes(b"png")

        with (
            patch.object(vtk_backend, "make_window", return_value=window) as make,
            patch.object(vtk_backend, "_write_png", write),
        ):
            animate(cache, self.spec, self.root / "frames")
        make.assert_called_once_with()
        self.assertEqual(window.Render.call_count, 2)
        self.assertEqual(window.AddRenderer.call_count, 2)
        self.assertEqual(window.RemoveRenderer.call_args_list, window.AddRenderer.call_args_list)
        window.Finalize.assert_called_once_with()

    def test_vtk_error_event_aborts_capture_and_finalizes(self):
        events = vtk.vtkObject()
        window = Mock()
        window.AddObserver = events.AddObserver
        window.RemoveObserver = events.RemoveObserver
        window.Render.side_effect = lambda: events.InvokeEvent("ErrorEvent", "context lost")
        with (
            patch.object(vtk_backend, "make_window", return_value=window),
            patch.object(vtk_backend, "_write_png") as write,
            self.assertRaisesRegex(RuntimeError, "context lost"),
            RenderSession() as session,
        ):
            session.render_png(self.manifest, self.mesh, self.spec, self.root / "frame.png")
        write.assert_not_called()
        self.assertFalse(events.HasObserver("ErrorEvent"))
        window.RemoveRenderer.assert_called_once_with(window.AddRenderer.call_args.args[0])
        window.Finalize.assert_called_once_with()
        self.assertIsNone(session.window)

    def test_still_finalizes_on_capture_failure(self):
        window = Mock()
        with (
            patch.object(vtk_backend, "make_window", return_value=window),
            patch.object(vtk_backend, "_write_png", side_effect=OSError("write failed")),
            self.assertRaisesRegex(OSError, "write failed"),
        ):
            render_png(self.manifest, self.mesh, self.spec, self.root / "frame.png")
        window.RemoveRenderer.assert_called_once_with(window.AddRenderer.call_args.args[0])
        window.Finalize.assert_called_once_with()

    @unittest.skipUnless(os.environ.get("NW_TEST_OFFSCREEN") == "1", "Needs offscreen OpenGL")
    def test_reused_context_matches_fresh_frames_and_releases_inputs(self):
        spec = self.spec
        annotated = replace(spec, frame=1, legend=True, caption=True)
        camera = Camera((1, 1, -6), (1, 1, 1), (0, 1, 0), 1.3)
        portrait = replace(
            spec,
            width=120,
            height=200,
            palette="gray",
            view=None,
            camera=camera,
            background=(1, 1, 1),
        )
        iso = dict(self.manifest, mode="isosurface")
        empty = {name: data[:0] for name, data in self.mesh.items()}
        volume = dict(self.manifest, mode="volume")
        grid = dict(
            dimensions=[2, 2, 2],
            spacing=[1, 1, 1],
            origin=[0, 0, 0],
            volume=np.arange(8),
            mask=np.arange(8) % 2,
        )
        thin = dict(
            dimensions=[1, 3, 1],
            spacing=[1, 0.5, 2],
            origin=[1, 0.5, 0],
            volume=np.array([7, 2, 4]),
        )
        cases = [
            (self.manifest, self.mesh, annotated),
            (iso, empty, spec),
            (volume, grid, spec),
            (volume, dict(grid, mask=np.zeros(8)), spec),
            (volume, thin, portrait),
            (volume, grid, annotated),
            (self.manifest, self.mesh, spec),
        ]
        for i, case in enumerate(cases):
            render_png(*case, self.root / f"fresh-{i}.png")

        # Track the native VTK objects, not just their Python wrappers.
        refs = []
        build = vtk_backend._frame_renderer

        def track(*args):
            renderer = build(*args)
            for actor in renderer.GetViewProps():
                if isinstance(actor, (vtk.vtkActor, vtk.vtkVolume)):
                    mapper = actor.GetMapper()
                    data = mapper.GetInput()
                    for item in (
                        actor,
                        mapper,
                        data,
                        data.GetCellData().GetScalars(),
                        data.GetPointData().GetScalars(),
                    ):
                        if item is not None:
                            ref = vtk.vtkWeakReference()
                            ref.Set(item)
                            refs.append(ref)
            return renderer

        with patch.object(vtk_backend, "_frame_renderer", track), RenderSession() as session:
            for i, case in enumerate(cases):
                with self.subTest(index=i):
                    path = self.root / f"shared-{i}.png"
                    session.render_png(*case, path)
                    if i == 0:
                        window = session.window
                        created = window.GetContextCreationTime()
                    self.assertIs(session.window, window)
                    window.MakeCurrent()
                    self.assertTrue(window.IsCurrent())
                    self.assertEqual(window.GetContextCreationTime(), created)
                    self.assertEqual(window.GetRenderers().GetNumberOfItems(), 0)
                    for ref in refs:
                        self.assertIsNone(ref.Get())
                    refs.clear()
                    image = pixels(path)
                    np.testing.assert_array_equal(image, pixels(self.root / f"fresh-{i}.png"))
                    self.assertEqual(bool(np.all(image == image[0, 0])), i in (1, 3))
