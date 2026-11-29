# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Run with the external VTK Python: python -m unittest discover -s tests."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import vtk
from vtk.util.numpy_support import numpy_to_vtk, vtk_to_numpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "numerixweave_viz"))
import worker


class MechanicsTests(unittest.TestCase):
    def test_playback_schedule(self):
        schedule = worker.playback_schedule([2.0, 2.25, 2.9], 0.1)
        self.assertEqual(schedule["start_frames"], [1, 4, 10])
        with self.assertRaisesRegex(ValueError, "share"):
            worker.playback_schedule([0, 0.21, 0.22], 0.1)
        with self.assertRaisesRegex(ValueError, "known"):
            worker.playback_schedule([None], 0.1)
        with self.assertRaisesRegex(ValueError, "exceeds"):
            worker.playback_schedule([0, 10], 1e-8)

    def test_tensor_layouts(self):
        # Hydrostatic pressure, uniaxial compression, pure shear in each plane.
        stress = np.array(
            [
                [7, 7, 7, 0, 0, 0],
                [-6, 0, 0, 0, 0, 0],
                [0, 0, 0, 2, 0, 0],
                [0, 0, 0, 0, 2, 0],
                [0, 0, 0, 0, 0, 2],
            ],
            dtype=float,
        )
        nine = stress[:, [0, 3, 4, 3, 1, 5, 4, 5, 2]]
        expected = [0, 6, *([np.sqrt(12)] * 3)]
        for layout, values in [("xx-yy-zz-xy-xz-yz", stress), ("row-major-9", nine)]:
            np.testing.assert_allclose(worker.von_mises(numpy_to_vtk(values), layout), expected)
        nine[0, 1] = 3
        with self.assertRaisesRegex(ValueError, "symmetric"):
            worker.von_mises(numpy_to_vtk(nine), "row-major-9")
        with self.assertRaisesRegex(ValueError, "component count"):
            worker.von_mises(numpy_to_vtk(stress), "row-major-9")

    def test_offline_conversion(self):
        # A discontinuous cell stress gives an exact hydrostatic/uniaxial oracle.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data = vtk.vtkImageData()
            data.SetDimensions(3, 2, 2)
            rows = np.array([[7.0, 7.0, 7.0, 0.0, 0.0, 0.0], [12.0, 0.0, 0.0, 0.0, 0.0, 0.0]])
            arr = numpy_to_vtk(rows)
            arr.SetName("Cauchy")
            data.GetCellData().AddArray(arr)
            writer = vtk.vtkXMLImageDataWriter()
            writer.SetFileName(str(root / "stress.vti"))
            writer.SetInputData(data)
            self.assertEqual(writer.Write(), 1)
            wrapper = Path(__file__).resolve().parents[1] / "prepare_cache.py"
            cmd = [
                sys.executable,
                str(wrapper),
                str(root / "stress.vti"),
                "--output",
                str(root / "cache"),
                "--field",
                "Cauchy",
                "--von-mises",
                "xx-yy-zz-xy-xz-yz",
                "--field-unit",
                "MPa",
                "--association",
                "CELL",
                "--mode",
                "slice",
                "--axis",
                "Z",
            ]
            result = subprocess.run(cmd, capture_output=True, text=True, check=True)
            meta = json.loads(result.stdout)
            self.assertEqual(meta["derived"]["stress_measure"], "Cauchy")
            self.assertEqual(meta["data_range"], [0, 12])
            self.assertEqual(
                meta["field_unit"], dict(label="MPa", source="override", declared=None)
            )
            with np.load(root / "cache" / meta["frames"][0]["file"]) as frame:
                np.testing.assert_array_equal(np.unique(frame["values"]), [0, 12])

    def test_vti_linear_point_sampling(self):
        data = vtk.vtkImageData()
        data.SetExtent(2, 5, -2, 0, 3, 4)
        data.SetOrigin(1, 2, 3)
        data.SetSpacing(0.2, 0.3, 0.4)
        xyz = np.array([data.GetPoint(i) for i in range(data.GetNumberOfPoints())])
        weights = np.array([1.0, 3.0, -2.0])
        array = numpy_to_vtk(xyz @ weights)
        array.SetName("linear")
        data.GetPointData().AddArray(array)
        args = SimpleNamespace(association="POINT", field="linear", component="0")
        with self.assertRaisesRegex(ValueError, "opt-in"):
            worker.volume_plan(data, args)
        args.sample_vti_points = True
        info = worker.volume_plan(data, args)
        values, mask = worker.volume_arrays(data, args, info)
        centers = [
            np.mean([data.GetPoint(data.GetCell(i).GetPointId(j)) for j in range(8)], axis=0)
            for i in range(data.GetNumberOfCells())
        ]
        np.testing.assert_allclose(values, np.array(centers) @ weights)
        self.assertTrue(mask.all())
        args.component = "dominant"
        with self.assertRaisesRegex(ValueError, "phase IDs"):
            worker.volume_plan(data, args)

    def test_warp_and_unit_declaration(self):
        mesh = vtk.vtkUnstructuredGrid()
        points = vtk.vtkPoints()
        points.InsertNextPoint(1, 2, 3)
        mesh.SetPoints(points)
        u = numpy_to_vtk(np.array([[2.0, 0.0, -1.0]]))
        u.SetName("U")
        u.GetInformation().Set(vtk.vtkDataArray.UNITS_LABEL(), "mm")
        mesh.GetPointData().AddArray(u)
        args = SimpleNamespace(
            field="U", association="POINT", component="0", warp_field="U", warp_scale=-2.0
        )
        with patch.object(worker, "read", return_value=mesh):
            warped, unit = worker.conversion_input(Path("mesh.vtu"), args)
            np.testing.assert_allclose(vtk_to_numpy(warped.GetPoints().GetData()), [[-3, 2, 5]])
            self.assertEqual(unit, dict(label="mm", source="VTK", declared="mm"))
            args.warp_field = "missing"
            with self.assertRaisesRegex(ValueError, "POINT vector"):
                worker.conversion_input(Path("mesh.vtu"), args)


if __name__ == "__main__":
    unittest.main()
