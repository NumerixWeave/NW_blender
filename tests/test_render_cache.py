# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise the scalar cache boundary with only NumPy and the standard library."""

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from nw_render.cache import load_cache


class ScalarCacheTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "cache"
        self.root.mkdir()
        self.frame = self.root / "sample.npz"
        self.mesh = dict(
            vertices=[[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]],
            triangles=[[0, 1, 2], [2, 3, 0]],
            values=[[0, 0, 0], [1, 1, 1]],
        )
        self.manifest = dict(
            schema_version=1,
            mode="surface",
            field="level",
            component="0",
            association="CELL",
            frames=[dict(index=0, file=self.frame.name, time=None)],
            times=[None],
            frame_count=1,
            bounds=[0, 1, 0, 1, 0, 0],
            range=[0, 1],
            field_unit={"source": "override", "label": "Pa"},
        )
        np.savez(self.frame, **self.mesh)

    def write_manifest(self, **changes):
        path = self.root / "manifest.json"
        path.write_text(json.dumps(self.manifest | changes), encoding="utf-8")
        return path

    def test_saved_snapshots_preserve_metadata_and_discontinuities(self):
        frames = [
            dict(index=0, file=self.frame.name, time=-2),
            dict(index=1, file="next.npz", time=0.125),
        ]
        values = (np.array(self.mesh["values"]) + 5).astype(">f8")
        np.savez_compressed(self.root / "next.npz", **(self.mesh | {"values": values}))
        path = self.write_manifest(
            frames=frames,
            frame_count=2,
            times=[-2, 0.125],
            playback={"mode": "hold", "start_frames": [1, 18], "time_per_frame": 0.125},
            data_range=[0, 6],
        )
        cache = load_cache(path)
        self.assertEqual(cache.manifest, json.loads(path.read_text()))
        first = cache.load_frame(0)
        self.assertEqual(first.keys(), self.mesh.keys())
        for key, expected in self.mesh.items():
            np.testing.assert_array_equal(first[key], expected)
        second = cache.load_frame(1)["values"]
        self.assertTrue(second.dtype.isnative)
        np.testing.assert_array_equal(second, values)
        for index in (-1, 2, True, 0.0):
            with self.subTest(index=index), self.assertRaises(ValueError):
                cache.load_frame(index)

    def test_corner_samples_and_empty_isosurface(self):
        values = [[0, 1, 2], [2, 3, 0]]
        np.savez(self.frame, **(self.mesh | {"values": values}))
        self.write_manifest(mode="slice", association="POINT")
        np.testing.assert_array_equal(load_cache(self.root).load_frame(0)["values"], values)
        self.write_manifest(mode="isosurface", iso_value=5, range=[0, 0])
        empty = np.empty((0, 3))
        np.savez(self.frame, vertices=empty, triangles=empty.astype(int), values=empty)
        self.assertEqual(load_cache(self.root).load_frame(0)["values"].shape, (0, 3))
        with self.assertRaises(ValueError):
            load_cache(self.write_manifest()).load_frame(0)

    def test_invalid_manifest(self):
        for changes in (
            dict(schema_version=True),
            dict(schema_version=2),
            dict(mode="layers"),
            dict(field=""),
            dict(association="EDGE"),
            dict(range=[1, 0]),
            dict(bounds=[0, 1, 0, 1, 0, float("inf")]),
            dict(frames=[]),
            dict(frame_count=2),
            dict(times=[]),
            dict(times=[float("nan")]),
            dict(times=[1]),
            dict(frames=[dict(index=1, file=self.frame.name)]),
            dict(frames=[dict(file=self.frame.name)] * 2, frame_count=2, times=[1, 1]),
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                load_cache(self.write_manifest(**changes))

    def test_local_files_only(self):
        outside = self.root.parent / "outside.npz"
        outside.write_bytes(self.frame.read_bytes())
        for name in ("../outside.npz", str(self.frame), r"C:\sample.npz", "missing.npz"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                load_cache(self.write_manifest(frames=[dict(file=name)]))
        cache = load_cache(self.write_manifest())
        self.frame.unlink()
        try:
            self.frame.symlink_to(outside)
        except OSError:
            self.skipTest("Creating symlinks is unavailable")
        with self.assertRaises(ValueError):
            cache.load_frame(0)

    def test_element_edges(self):
        cache = load_cache(self.write_manifest())
        edges = np.array([[True, True, False], [True, True, False]])
        np.savez(self.frame, **self.mesh, element_edges=edges)
        np.testing.assert_array_equal(cache.load_frame(0)["element_edges"], edges)
        for bad in (edges.astype(int), edges[:1], edges.ravel(), edges.astype(object)):
            np.savez(self.frame, **self.mesh, element_edges=bad)
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                cache.load_frame(0)

    def test_bad_mesh_and_archive(self):
        cache = load_cache(self.write_manifest())
        for changes in (
            dict(triangles=[[0, 1, -1], [2, 3, 0]]),
            dict(triangles=[[0, 1, 4], [2, 3, 0]]),
            dict(triangles=np.zeros((2, 3), dtype=float)),
            dict(vertices=[[0, 1]] * 4),
            dict(vertices=[[0, 1, np.nan]] * 4),
            dict(values=[[np.inf] * 3] * 2),
            dict(values=[[1, 1, 2], [0, 0, 0]]),
            dict(values=np.arange(6)),
            dict(values=np.zeros((2, 3), dtype=object)),
        ):
            np.savez(self.frame, **(self.mesh | changes))
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                cache.load_frame(0)
        np.savez(self.frame, values=self.mesh["values"])
        with self.assertRaises(ValueError):
            cache.load_frame(0)
        self.frame.write_bytes(b"broken archive")
        with self.assertRaises(ValueError):
            cache.load_frame(0)

    def test_volume_grid_and_required_mask(self):
        grid = dict(
            dimensions=[2, 1, 2],
            spacing=[0.5, 1, 2],
            origin=[-1, 0, 2],
            bounds=[-1, 0, 0, 1, 2, 6],
        )
        data = dict(**grid, volume=[1, 0, 2, 3], mask=[True, False, True, True])
        path = self.write_manifest(
            mode="volume",
            mask_required=True,
            frames=[dict(file=self.frame.name, valid_voxels=3, **grid)],
            **grid,
        )
        cache = load_cache(path)
        np.savez(self.frame, **data)
        actual = cache.load_frame(0)
        for key, expected in data.items():
            np.testing.assert_array_equal(actual[key], expected)
        for changes in (
            dict(mask=[1, 0, 2, 1]),
            dict(mask=[1, 0]),
            dict(mask=[1, 1, 1, 1]),
            dict(volume=[1, 0, 2]),
            dict(spacing=[0, 1, 2]),
            dict(dimensions=[-2, 1, -2]),
            dict(bounds=[-1, 0, 0, 1, 2, 8]),
        ):
            np.savez(self.frame, **(data | changes))
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                cache.load_frame(0)
        del data["mask"]
        np.savez(self.frame, **data)
        with self.assertRaisesRegex(ValueError, "mask"):
            cache.load_frame(0)

    def test_volume_can_change_grid_between_saved_frames(self):
        first = dict(dimensions=[1, 1, 1], spacing=[1] * 3, origin=[0] * 3, bounds=[0, 1] * 3)
        second = dict(first, dimensions=[2, 1, 1], bounds=[0, 2, 0, 1, 0, 1])
        frames = [dict(file=self.frame.name, **first), dict(file="next.npz", **second)]
        path = self.write_manifest(
            mode="volume",
            mask_required=True,
            frames=frames,
            times=[0, 1],
            frame_count=2,
            **dict(first, bounds=second["bounds"]),
        )
        np.savez(self.frame, volume=[2], mask=[1], **first)
        np.savez(self.root / "next.npz", volume=[3, 4], mask=[1, 1], **second)
        cache = load_cache(path)
        np.testing.assert_array_equal(cache.load_frame(0)["bounds"], first["bounds"])
        np.testing.assert_array_equal(cache.load_frame(1)["dimensions"], second["dimensions"])
