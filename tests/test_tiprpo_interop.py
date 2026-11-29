# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Convert files written by the NumerixWeave tiprpo writers.

The fixtures in tests/data/tiprpo_0_6_0 were written once by the tiprpo 0.6.0
VTU, VTI and PVD writers (see the README there). Nothing here imports tiprpo.
The expected values below restate what was written.
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import vtk
from vtk.util.numpy_support import vtk_to_numpy

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests" / "data" / "tiprpo_0_6_0"
sys.path.insert(0, str(ROOT))
import prepare_pvti

worker = prepare_pvti.worker

TIMES = [0.0, 0.5]
X = np.repeat([0.0, 1.0, 2.0], 4)  # x of the 12 points, in writer order
LEVEL = [[0.0, 1.0], [1.0, 3.0]]  # cell scalar "level" per step
VOXEL_LEVEL = [1.0, 2.0]  # VTI cell scalar "level"


def run_cache(source, *options):
    with tempfile.TemporaryDirectory() as tmp:
        output = Path(tmp) / "cache"
        command = [
            sys.executable,
            str(ROOT / "prepare_cache.py"),
            str(source),
            "--output",
            str(output),
            *options,
        ]
        done = subprocess.run(command, capture_output=True, text=True)
        if done.returncode:
            raise AssertionError(done.stderr[-1500:])
        manifest = json.loads(done.stdout)
        frames = []
        for frame in manifest["frames"]:
            with np.load(output / frame["file"]) as arrays:
                frames.append({name: arrays[name] for name in arrays.files})
        return manifest, frames


class TiprpoWriterInterop(unittest.TestCase):
    def test_vtu_arrays_as_written(self):
        for step in (0, 1):
            data = worker.read(DATA / f"mesh_{step:04d}.vtu")
            self.assertEqual((data.GetNumberOfPoints(), data.GetNumberOfCells()), (12, 2))
            self.assertEqual(
                set(vtk_to_numpy(data.GetCellTypesArray()).tolist()), {vtk.VTK_HEXAHEDRON}
            )
            point = data.GetPointData()
            self.assertEqual(
                [point.GetArrayName(i) for i in range(point.GetNumberOfArrays())],
                ["temperature", "displacement"],
            )
            np.testing.assert_array_equal(
                vtk_to_numpy(point.GetArray("temperature")), X * (1 + step) + 10 * step
            )
            displacement = vtk_to_numpy(point.GetArray("displacement"))
            self.assertEqual(displacement.shape, (12, 3))
            np.testing.assert_allclose(displacement[:, 0], 0.1 * X * (1 + step), rtol=1e-6)
            np.testing.assert_array_equal(displacement[:, 1:], 0)
            np.testing.assert_array_equal(
                vtk_to_numpy(data.GetCellData().GetArray("level")), LEVEL[step]
            )

    def test_pvd_inspection(self):
        info = worker.inspect(str(DATA / "series.pvd"))
        self.assertEqual(info["times"], TIMES)
        self.assertEqual(info["frame_count"], 2)
        self.assertEqual(
            [(f["name"], f["association"], f["components"]) for f in info["fields"]],
            [("level", "CELL", 1), ("temperature", "POINT", 1), ("displacement", "POINT", 3)],
        )
        self.assertEqual((info["points"], info["cells"]), (12, 2))
        self.assertEqual(info["bounds"], [0, 2, 0, 1, 0, 1])

    def test_cell_series_surface(self):
        manifest, frames = run_cache(
            DATA / "series.pvd",
            "--field",
            "level",
            "--association",
            "CELL",
            "--component",
            "0",
            "--mode",
            "surface",
        )
        self.assertEqual(manifest["times"], TIMES)
        self.assertEqual([f["time"] for f in manifest["frames"]], TIMES)
        self.assertEqual(manifest["data_range"], [0, 3])
        self.assertEqual(manifest["bounds"], [0, 2, 0, 1, 0, 1])
        for frame, expected in zip(frames, LEVEL):
            np.testing.assert_array_equal(np.unique(frame["values"]), expected)
            self.assertEqual(frame["vertices"].shape, (12, 3))
            np.testing.assert_array_equal(frame["vertices"].min(axis=0), [0, 0, 0])
            np.testing.assert_array_equal(frame["vertices"].max(axis=0), [2, 1, 1])

    def test_point_scalar_and_vector_magnitude(self):
        manifest, frames = run_cache(
            DATA / "series.pvd",
            "--field",
            "temperature",
            "--association",
            "POINT",
            "--component",
            "0",
            "--mode",
            "surface",
        )
        self.assertEqual(manifest["data_range"], [0, 14])
        for step, frame in enumerate(frames):
            np.testing.assert_allclose(
                np.sort(np.unique(frame["values"])), np.sort(np.unique(X * (1 + step) + 10 * step))
            )
        manifest, _ = run_cache(
            DATA / "series.pvd",
            "--field",
            "displacement",
            "--association",
            "POINT",
            "--component",
            "magnitude",
            "--mode",
            "surface",
        )
        self.assertAlmostEqual(manifest["data_range"][0], 0, places=7)
        self.assertAlmostEqual(manifest["data_range"][1], 0.4, places=6)

    def test_time_window_and_playback(self):
        manifest, frames = run_cache(
            DATA / "series.pvd",
            "--field",
            "level",
            "--association",
            "CELL",
            "--component",
            "0",
            "--mode",
            "surface",
            "--time-window",
            "0.25",
            "1",
        )
        self.assertEqual(manifest["times"], [0.5])
        self.assertEqual(len(frames), 1)
        manifest, _ = run_cache(
            DATA / "series.pvd",
            "--field",
            "level",
            "--association",
            "CELL",
            "--component",
            "0",
            "--mode",
            "surface",
            "--time-step",
            "0.25",
        )
        self.assertEqual(manifest["playback"]["start_frames"], [1, 3])

    def test_vti_inspection_and_volume(self):
        info = worker.inspect(str(DATA / "voxel.vti"))
        self.assertEqual(
            (info["dimensions"], info["origin"], info["spacing"]),
            ([3, 2, 2], [1, 2, 3], [0.5, 0.25, 2]),
        )
        self.assertEqual(
            [(f["name"], f["association"], f["components"]) for f in info["fields"]],
            [("level", "CELL", 1), ("vec", "CELL", 3)],
        )
        data = worker.read(DATA / "voxel.vti")
        vector = vtk_to_numpy(data.GetCellData().GetArray("vec"))
        np.testing.assert_array_equal(vector, np.outer(VOXEL_LEVEL, [1, 2, 3]))
        manifest, frames = run_cache(
            DATA / "voxel.vti",
            "--field",
            "level",
            "--association",
            "CELL",
            "--component",
            "0",
            "--mode",
            "volume",
        )
        self.assertEqual(manifest["dimensions"], [2, 1, 1])
        self.assertEqual(manifest["data_range"], [1, 2])
        np.testing.assert_array_equal(frames[0]["volume"].ravel(order="F"), VOXEL_LEVEL)
        self.assertTrue(frames[0]["mask"].all())
        manifest, _ = run_cache(
            DATA / "voxel.vti",
            "--field",
            "vec",
            "--association",
            "CELL",
            "--component",
            "magnitude",
            "--mode",
            "volume",
        )
        np.testing.assert_allclose(manifest["data_range"], np.array(VOXEL_LEVEL) * np.sqrt(14))


if __name__ == "__main__":
    unittest.main()
