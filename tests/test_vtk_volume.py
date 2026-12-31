# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check VTK cell grids, masks and optical depth, including opt-in EGL pixels."""

import os
import tempfile
import unittest
from pathlib import Path

import numpy as np
import vtk
from vtk.util.numpy_support import vtk_to_numpy

from nw_render.spec import RenderSpec, colors
from nw_render.vtk_backend import render_png
from nw_render.vtk_volume import make_volume


class VolumeTests(unittest.TestCase):
    def setUp(self):
        self.manifest = {
            "mode": "volume",
            "range": [0, 9],
            "bounds": [10, 16, -2, 4, 1, 1.5],
            "frames": [{"spacing": [1, 2, 3]}, {"spacing": [2, 3, 0.5]}],
        }
        self.frame = {
            "dimensions": np.array([3, 2, 1]),
            "origin": np.array([10, -2, 1]),
            "spacing": np.array([2, 3, 0.5]),
            "volume": np.array([0, 0, 3, 6, 91, 8]),
            "mask": np.array([1, 0, 1, 1, 0, 1]),
        }

    def test_cell_extent_order_and_separate_mask(self):
        actor = make_volume(self.manifest, self.frame, RenderSpec(frame=1))
        mapper = actor.GetMapper()
        self.assertIsInstance(mapper, vtk.vtkGPUVolumeRayCastMapper)
        self.assertEqual(mapper.GetScalarMode(), vtk.VTK_SCALAR_MODE_USE_CELL_DATA)
        grid = mapper.GetInput()
        self.assertEqual(grid.GetDimensions(), (4, 3, 2))
        self.assertEqual(grid.GetBounds(), tuple(self.manifest["bounds"]))
        mask = mapper.GetMaskInput()
        self.assertEqual(mask.GetBounds(), grid.GetBounds())
        self.assertEqual(mapper.GetMaskType(), mapper.BinaryMaskType)
        valid = vtk_to_numpy(mask.GetCellData().GetScalars())
        np.testing.assert_array_equal(valid, 255 * self.frame["mask"])
        samples = vtk_to_numpy(grid.GetCellData().GetScalars())
        np.testing.assert_allclose(samples[valid != 0], [0, 1 / 3, 2 / 3, 8 / 9])
        self.assertEqual(samples.max(), np.float32(8 / 9))
        self.assertEqual(self.frame["volume"][4], 91)

    def test_palette_opacity_and_reference_length(self):
        actor = make_volume(self.manifest, self.frame, RenderSpec(frame=1))
        prop = actor.GetProperty()
        self.assertFalse(prop.GetShade())
        self.assertEqual(prop.GetInterpolationType(), vtk.VTK_NEAREST_INTERPOLATION)
        self.assertEqual(prop.GetScalarOpacityUnitDistance(), 1)
        self.assertAlmostEqual(prop.GetScalarOpacity().GetValue(0.5), 0.20)
        anchors = np.linspace(0, 1, 4)
        actual = np.array([prop.GetRGBTransferFunction().GetColor(t) for t in anchors])
        np.testing.assert_allclose(actual * 255, colors(anchors, (0, 1)))

        spec = RenderSpec(
            scalar_range=(3, 6), palette="gray", volume_opacity=(1, 0), volume_unit_distance=2.5
        )
        actor = make_volume(self.manifest, self.frame, spec)
        samples = vtk_to_numpy(actor.GetMapper().GetInput().GetCellData().GetScalars())
        np.testing.assert_array_equal(samples[self.frame["mask"] != 0], [0, 0, 1, 1])
        prop = actor.GetProperty()
        self.assertEqual(prop.GetScalarOpacityUnitDistance(), 2.5)
        self.assertAlmostEqual(prop.GetScalarOpacity().GetValue(0.25), 0.75)
        np.testing.assert_allclose(prop.GetRGBTransferFunction().GetColor(0.5), [0.5] * 3)

    def test_constant_field_without_mask_or_first_grid_metadata(self):
        del self.frame["mask"]
        self.frame["volume"].fill(7)
        actor = make_volume({"range": [7, 7]}, self.frame, RenderSpec())
        self.assertIsNone(actor.GetMapper().GetMaskInput())
        self.assertEqual(actor.GetMapper().GetInput().GetScalarRange(), (0, 0))
        self.assertEqual(actor.GetProperty().GetScalarOpacityUnitDistance(), 0.5)

    def test_invalid_first_grid_spacing(self):
        self.manifest["frames"][0]["spacing"] = [1, 0, 1]
        with self.assertRaisesRegex(ValueError, "first-grid spacing"):
            make_volume(self.manifest, self.frame, RenderSpec(frame=1))

    def test_fully_transparent_frames(self):
        for opacity, limits in [((0, 0), (0, 9)), ((0, 1), (8, 9)), ((1, 0), (-1, 0))]:
            spec = RenderSpec(volume_opacity=opacity, scalar_range=limits)
            self.assertIsNone(make_volume(self.manifest, self.frame, spec))
        self.frame["mask"].fill(0)
        self.assertIsNone(make_volume(self.manifest, self.frame, RenderSpec()))

    def pixels(self, **kwargs):
        spec = RenderSpec(width=120, height=120, caption=False, legend=False, **kwargs)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "volume.png"
            render_png(self.manifest, self.frame, spec, path)
            reader = vtk.vtkPNGReader()
            reader.SetFileName(str(path))
            reader.Update()
            rgb = vtk_to_numpy(reader.GetOutput().GetPointData().GetScalars())
            return rgb.reshape(spec.height, spec.width, 3).copy()

    @unittest.skipUnless(os.environ.get("NW_TEST_OFFSCREEN") == "1", "Needs offscreen OpenGL")
    def test_thin_grid_keeps_physical_zero_and_skips_invalid_cells(self):
        image = self.pixels(view="+z", volume_opacity=(1, 1))
        # The 6x6 domain fills 108 pixels from x=6 to x=113. Check both
        # sides of each mask boundary, including the row with a masked 91.
        background = image[0, 0]
        for y, values in ((30, [0, 3]), (90, [6, 8])):
            np.testing.assert_array_equal(image[y, 42:78], np.tile(background, (36, 1)))
            expected = colors(np.repeat(values, 2), (0, 9))
            np.testing.assert_allclose(image[y, [6, 41, 78, 113]], expected, atol=2)
        self.frame["mask"].fill(0)
        self.assertTrue((self.pixels(view="+z") == background).all())

    @unittest.skipUnless(os.environ.get("NW_TEST_OFFSCREEN") == "1", "Needs offscreen OpenGL")
    def test_physical_opacity_and_compositing_order(self):
        self.frame = {
            "dimensions": np.array([1, 1, 2]),
            "origin": np.array([10, -2, 1]),
            "spacing": np.array([1, 1, 2]),
            "volume": np.array([9, 0]),
        }
        self.manifest["bounds"] = [10, 11, -2, -1, 1, 5]
        # Each layer is two reference lengths deep: 1 - (1 - 0.5)^2 = 0.75.
        # Looking through the black layer attenuates the white layer by 75%.
        for view, expected in (("+z", 0.25 * 0.75), ("-z", 0.75)):
            image = self.pixels(
                view=view, palette="gray", volume_opacity=(0.5, 0.5), background=(0, 0, 0)
            )
            np.testing.assert_allclose(image[60, 60], 255 * expected, atol=2)
        # A masked foreground must reveal the full contribution of the back layer.
        self.frame["mask"] = np.array([1, 0])
        image = self.pixels(
            view="+z", palette="gray", volume_opacity=(0.5, 0.5), background=(0, 0, 0)
        )
        np.testing.assert_allclose(image[60, 60], 255 * 0.75, atol=2)
