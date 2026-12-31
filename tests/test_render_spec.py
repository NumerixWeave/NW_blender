# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Render contract tests that need only NumPy and the standard library."""

import json
import unittest
from dataclasses import FrozenInstanceError

import numpy as np

from nw_render.spec import Camera, RenderSpec, colors

_CAMERA = dict(position=[0, 0, 3], target=[0, 0, 0], up=[0, 1, 0], parallel_scale=2)


class RenderSpecTests(unittest.TestCase):
    def test_defaults_and_named_views(self):
        spec = RenderSpec.from_dict({})
        self.assertEqual((spec.width, spec.height, spec.frame, spec.view), (1280, 720, 0, "iso"))
        self.assertEqual((spec.legend, spec.caption, spec.palette), (True, True, "nw"))
        self.assertEqual(spec.to_dict()["schema_version"], 1)
        for view in ("iso", "+x", "-x", "+y", "-y", "+z", "-z"):
            spec = RenderSpec(view=view)
            self.assertEqual(RenderSpec.from_dict(json.loads(json.dumps(spec.to_dict()))), spec)

    def test_volume_opacity_and_distance(self):
        self.assertEqual(RenderSpec().volume_opacity, (0.05, 0.35))
        self.assertIsNone(RenderSpec().volume_unit_distance)
        spec = RenderSpec.from_dict({"volume_opacity": [1, 0], "volume_unit_distance": 0.01})
        self.assertEqual(spec.volume_opacity, (1, 0))
        self.assertEqual(spec.volume_unit_distance, 0.01)
        self.assertEqual(RenderSpec.from_dict(json.loads(json.dumps(spec.to_dict()))), spec)

    def test_custom_camera_round_trip_and_immutability(self):
        data = dict(camera=_CAMERA, background=[1, 0, 0], frame=3, scalar_range=[-2, 6])
        spec = RenderSpec.from_dict(data)
        self.assertEqual(spec.camera, Camera(**_CAMERA))
        encoded = spec.to_dict()
        self.assertNotIn("view", encoded)
        self.assertEqual(json.loads(json.dumps(encoded, allow_nan=False)), encoded)
        self.assertEqual(RenderSpec.from_dict(encoded), spec)
        data["background"][0] = 0
        encoded["camera"]["target"][0] = 1
        self.assertEqual(spec.background, (1, 0, 0))
        self.assertEqual(spec.camera.target, (0, 0, 0))
        self.assertEqual(spec.scalar_range, (-2, 6))
        with self.assertRaises(FrozenInstanceError):
            spec.width = 42

    def test_bad_settings_rejected_in_python_and_json(self):
        for kwargs in (
            dict(schema_version=True),
            dict(schema_version=2),
            dict(width=0),
            dict(width=True),
            dict(height=720.0),
            dict(height=8193),
            dict(width=8192, height=4097),
            dict(frame=False),
            dict(frame=-1),
            dict(legend="false"),
            dict(caption=0),
            dict(view="X"),
            dict(palette="rainbow"),
            dict(background=[1, 0]),
            dict(background=[0, 0, 1.01]),
            dict(background=[False, 0, 1]),
            dict(background=[0, 0, np.nan]),
            dict(volume_opacity=[0, 1.1]),
            dict(volume_opacity=[0]),
            dict(volume_opacity=[np.nan, 0]),
            dict(volume_opacity=[0, True]),
            dict(volume_unit_distance=0),
            dict(volume_unit_distance=-0.5),
            dict(volume_unit_distance=np.inf),
            dict(volume_unit_distance="0.2"),
            dict(scalar_range=[1, 0]),
            dict(scalar_range=[1, np.inf]),
            dict(scalar_range=["0", 1]),
            dict(scalar_range=[1, 2, 3]),
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    RenderSpec(**kwargs)
                with self.assertRaises(ValueError):
                    RenderSpec.from_dict(kwargs)

    def test_invalid_objects_and_camera(self):
        for data in (
            [],
            dict(wdith=10),
            dict(view=None),
            dict(camera=[]),
            dict(camera=dict(up=[1, 0, 0])),
            dict(camera=dict(_CAMERA, zoom=2)),
            dict(camera=_CAMERA, view="iso"),
        ):
            with self.subTest(data=data), self.assertRaises(ValueError):
                RenderSpec.from_dict(data)
        with self.assertRaises(ValueError):
            RenderSpec(view="+z", camera=Camera(**_CAMERA))
        for kwargs in (
            dict(position=[0, 0, 0]),
            dict(target=[0, 1]),
            dict(up=[0, 0, 0]),
            dict(up=[0, 0, -1]),
            dict(up=[0, np.nan, 1]),
            dict(parallel_scale=0),
            dict(parallel_scale=True),
            dict(parallel_scale=np.inf),
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                Camera(**(_CAMERA | kwargs))


class ColorTests(unittest.TestCase):
    def test_nw_ramp_clipping_and_shape(self):
        result = colors([[-1, 0, 1], [2, 3, 4]], (0, 3), "nw")
        self.assertEqual(result.dtype, np.uint8)
        self.assertEqual(result.shape, (2, 3, 3))
        np.testing.assert_array_equal(
            result,
            [
                [[13, 20, 115], [13, 20, 115], [13, 140, 191]],
                [[115, 204, 107], [255, 230, 20], [255, 230, 20]],
            ],
        )
        np.testing.assert_array_equal(colors(0.5, (0, 3), "nw"), [13, 80, 153])

    def test_gray_and_nonfinite_values(self):
        result = colors([-1, 0, 1, np.nan, np.inf, -np.inf], (-1, 1), "gray")
        np.testing.assert_array_equal(result[:3], [[0] * 3, [128] * 3, [255] * 3])
        np.testing.assert_array_equal(result[3:], [[255, 0, 255]] * 3)
        np.testing.assert_array_equal(colors([1, 2], (1, 1), "nw"), [[13, 20, 115]] * 2)
        np.testing.assert_array_equal(colors(0, (-1e308, 1e308), "gray"), [128] * 3)
        self.assertEqual(colors([], (1, 1), "nw").shape, (0, 3))
