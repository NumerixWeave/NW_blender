# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Checks of captions and outlines in a layer cache, without Blender."""

import importlib.util
import sys
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

_FILE = Path(__file__).resolve().parents[1] / "numerixweave_viz" / "layer_scene.py"
_spec = importlib.util.spec_from_file_location("layer_scene_alone", _FILE)
scene = importlib.util.module_from_spec(_spec)
with mock.patch.dict(sys.modules, bpy=mock.Mock(), mathutils=mock.Mock()):
    _spec.loader.exec_module(scene)


class LayerSceneTests(unittest.TestCase):
    def test_captions_belong_to_all_frames_or_to_none(self):
        frames = [dict(frame=1), dict(frame=2)]
        self.assertIsNone(scene.frame_captions(frames))
        self.assertIsNone(scene.frame_captions([dict(frame=1, caption=None)]))
        frames[0]["caption"] = "Step 0\nOrange: σ above 5 MPa"
        with self.assertRaisesRegex(ValueError, "Frame 2 has no caption"):
            scene.frame_captions(frames)
        frames[1]["caption"] = "Step 1"
        self.assertEqual(scene.frame_captions(frames), [f["caption"] for f in frames])

    def test_bad_captions_name_their_frame(self):
        for caption in ("", "a\n\nb", "a\tb", "a" * 101, "\n".join("abcdefg"), 3, ["a"]):
            with (
                self.subTest(caption=caption),
                self.assertRaisesRegex(ValueError, "caption of frame 7 must be text of 1 to 6"),
            ):
                scene.frame_captions([dict(frame=7, caption=caption)])

    def test_outline_is_optional_and_checked(self):
        points, lines = np.eye(3), np.array([[0, 1], [1, 2]])
        self.assertIsNone(scene.outline_of(dict(points0=points), "0.npz"))
        ends = scene.outline_of(dict(outline_points=points, outline_lines=lines), "0.npz")
        np.testing.assert_array_equal(ends, points[lines])
        for changes, text in (
            (dict(outline_lines=None), "needs both"),
            (dict(outline_points=None), "needs both"),
            (dict(outline_points=points[:, :2]), "shaped .P, 3."),
            (dict(outline_points=points * np.nan), "finite numbers"),
            (dict(outline_lines=lines + 1), "point numbers"),
            (dict(outline_lines=lines - 1), "point numbers"),
            (dict(outline_lines=lines * 1.0), "point numbers"),
            (dict(outline_lines=lines.ravel()), "shaped .L, 2."),
        ):
            arrays = dict(outline_points=points, outline_lines=lines) | changes
            arrays = {k: v for k, v in arrays.items() if v is not None}
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, text):
                scene.outline_of(arrays, "0.npz")

    def test_tubes_have_the_radius_around_their_lines(self):
        ends = np.array([[[0, 0, 0], [2, 0, 0]], [[1, 1, 1], [1, 1, 1]], [[0, 0, 0], [1, 2, 3]]])
        vertices, faces = scene.tubes(ends.astype(float), 0.1)
        # The line without a length is left out.
        self.assertEqual((vertices.shape, faces.shape), ((12, 3), (6, 4)))
        self.assertEqual(sorted(set(faces.ravel())), list(range(12)))
        for number, (start, end) in enumerate(ends[[0, 2]]):
            along = (end - start) / np.linalg.norm(end - start)
            for at, corners in zip((start, end), vertices[6 * number :][:6].reshape(2, 3, 3)):
                np.testing.assert_allclose(np.linalg.norm(corners - at, axis=1), 0.1)
                np.testing.assert_allclose((corners - at) @ along, 0, atol=1e-12)


if __name__ == "__main__":
    unittest.main()
