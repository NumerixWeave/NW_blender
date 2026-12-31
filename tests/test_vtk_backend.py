# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check the actual VTK mesh, scalar mapping and camera without creating a GL context."""

import unittest

import numpy as np
import vtk
from vtk.util.numpy_support import vtk_to_numpy

from nw_render.spec import Camera, RenderSpec, colors
from nw_render.vtk_backend import _caption, _legend, _mesh_actor, _set_camera, render_png


class MeshTests(unittest.TestCase):
    def setUp(self):
        self.frame = {
            "vertices": np.array([[0, 0, 0], [2, 0, 0], [2, 1, 0], [0, 1, 0]], dtype=float),
            "triangles": np.array([[0, 1, 2], [0, 2, 3]], dtype=np.int32),
            "values": np.array([[2, 2, 2], [7, 7, 7]], dtype=float),
        }
        self.manifest = {"mode": "surface", "association": "CELL", "range": [0, 10]}

    def test_cell_color_does_not_interpolate_or_rescale_to_frame(self):
        for mode in ("surface", "slice"):
            with self.subTest(mode=mode):
                actor = _mesh_actor(dict(self.manifest, mode=mode), self.frame, RenderSpec())
                self.assertFalse(actor.GetProperty().GetLighting())
                mapper = actor.GetMapper()
                self.assertEqual(mapper.GetScalarMode(), vtk.VTK_SCALAR_MODE_USE_CELL_DATA)
                self.assertEqual(mapper.GetColorMode(), vtk.VTK_COLOR_MODE_DIRECT_SCALARS)
                mesh = mapper.GetInput()
                self.assertEqual(mesh.GetNumberOfPoints(), 4)
                self.assertEqual(mesh.GetNumberOfPolys(), 2)
                self.assertIsNone(mesh.GetPointData().GetScalars())
                actual = vtk_to_numpy(mapper.MapScalars(1.0))[:, :3]
                expected = colors(np.array([2, 7]), (0, 10), "nw")
                np.testing.assert_array_equal(actual, expected)

    def test_shared_vertices_keep_distinct_corner_colors(self):
        spec = RenderSpec(scalar_range=(2.0, 7.0), palette="gray")
        self.frame["values"] = np.array([[0, 3, 4], [5, 6, 9]], dtype=float)
        for association, mode in (("POINT", "surface"), ("POINT", "slice"), ("CELL", "isosurface")):
            with self.subTest(association=association, mode=mode):
                manifest = dict(self.manifest, mode=mode, association=association)
                mapper = _mesh_actor(manifest, self.frame, spec).GetMapper()
                self.assertEqual(mapper.GetScalarMode(), vtk.VTK_SCALAR_MODE_USE_POINT_DATA)
                mesh = mapper.GetInput()
                self.assertEqual(mesh.GetNumberOfPoints(), 6)
                self.assertEqual(mesh.GetPoint(0), mesh.GetPoint(3))
                self.assertIsNone(mesh.GetCellData().GetScalars())
                actual = vtk_to_numpy(mapper.MapScalars(1.0))[:, :3]
                expected = colors(self.frame["values"].ravel(), (2, 7), "gray")
                np.testing.assert_array_equal(actual, expected)
                self.assertFalse(np.array_equal(actual[0], actual[3]))

    def test_empty_isosurface_has_no_fabricated_geometry(self):
        frame = {key: array[:0] for key, array in self.frame.items()}
        actor = _mesh_actor(dict(self.manifest, mode="isosurface"), frame, RenderSpec())
        self.assertEqual(actor.GetMapper().GetInput().GetNumberOfCells(), 0)

    def test_reject_volume_before_accessing_mesh_arrays(self):
        with self.assertRaisesRegex(ValueError, "volume"):
            _mesh_actor({"mode": "volume"}, {}, RenderSpec())


class PresentationTests(unittest.TestCase):
    def test_auto_camera_fits_source_bounds_in_portrait(self):
        renderer = vtk.vtkRenderer()
        spec = RenderSpec(width=320, height=640, view="+z", legend=False, caption=False)
        _set_camera(renderer, [-2, 6, 0, 1, 1, 5], spec)
        camera = renderer.GetActiveCamera()
        self.assertTrue(camera.GetParallelProjection())
        self.assertEqual(camera.GetFocalPoint(), (2, 0.5, 3))
        self.assertEqual(camera.GetDirectionOfProjection(), (0, 0, -1))
        self.assertEqual(camera.GetViewUp(), (0, 1, 0))
        self.assertGreater(camera.GetParallelScale() * spec.width / spec.height, 4)

    def test_custom_camera_is_not_refit(self):
        renderer = vtk.vtkRenderer()
        custom = Camera(position=(0, -7, 2), target=(0, 0, 2), up=(0, 0, 1), parallel_scale=0.7)
        _set_camera(renderer, [-2, 6, 0, 1, 1, 5], RenderSpec(view=None, camera=custom))
        camera = renderer.GetActiveCamera()
        self.assertEqual(camera.GetPosition(), custom.position)
        self.assertEqual(camera.GetFocalPoint(), custom.target)
        self.assertEqual(camera.GetViewUp(), custom.up)
        self.assertEqual(camera.GetParallelScale(), custom.parallel_scale)

    def test_legend_matches_palette(self):
        table = _legend((2, 7), RenderSpec(), (1, 1, 1)).GetLookupTable()
        self.assertEqual(table.GetRange(), (2, 7))
        endpoints = vtk_to_numpy(table.GetTable())[[0, -1], :3]
        np.testing.assert_array_equal(endpoints, colors(np.array([2, 7]), (2, 7), "nw"))

    def test_legend_for_constant_or_indistinguishable_ticks(self):
        ink = (1, 1, 1)
        bar = _legend((1, 1), RenderSpec(), ink)
        self.assertEqual(bar.GetNumberOfLabels(), 1)
        table = vtk_to_numpy(bar.GetLookupTable().GetTable())
        self.assertTrue((table == table[0]).all())
        for limits in ((-1e308, 1e308), (1.1234567, 1.123457)):
            bar = _legend(limits, RenderSpec(), ink)
            self.assertEqual(bar.GetNumberOfLabels(), 0)
            self.assertEqual(bar.GetTitle(), f"{limits[0]} to {limits[1]}")

    def test_reject_tiny_annotations_before_creating_window(self):
        with self.assertRaisesRegex(ValueError, "32 pixels"):
            render_png({}, {}, RenderSpec(width=1), None)

    def test_caption_uses_saved_time(self):
        ink = (1, 1, 1)
        manifest = {
            "field": "level",
            "field_unit": {"label": "MPa"},
            "association": "POINT",
            "component": "0",
            "times": [0, 0.0123],
        }
        caption = _caption(manifest, 1, ink).GetInput()
        self.assertIn("level [MPa]", caption)
        self.assertIn("0.0123", caption)
        self.assertNotIn("t =", _caption(dict(manifest, times=[None]), 0, ink).GetInput())
