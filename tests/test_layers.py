# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

import json
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import vtk
from vtk.util.numpy_support import numpy_to_vtk

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import prepare_layers


def fixture(path):
    points = vtk.vtkPoints()
    mesh = vtk.vtkUnstructuredGrid()
    for i in range(4):
        for x, y, z in [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)]:
            points.InsertNextPoint(2 * i + x, y, z)
        mesh.InsertNextCell(vtk.VTK_TETRA, 4, list(range(i * 4, i * 4 + 4)))
    mesh.SetPoints(points)
    # First cell is exactly .75 in field A despite three nodes above the threshold.
    for name, values in [("A", [0, 1, 1, 1] + [1] * 8 + [0] * 4), ("B", [0] * 8 + [1] * 8)]:
        a = numpy_to_vtk(np.array(values, dtype=float))
        a.SetName(name)
        mesh.GetPointData().AddArray(a)
    wr = vtk.vtkXMLUnstructuredGridWriter()
    wr.SetInputData(mesh)
    wr.SetFileName(str(path / "first.vtu"))
    assert wr.Write()
    mesh.GetPointData().GetArray("A").Fill(0)
    wr.SetFileName(str(path / "second.vtu"))
    assert wr.Write()
    r = ET.Element("VTKFile", type="Collection")
    c = ET.SubElement(r, "Collection")
    for t, f in [(2, "first"), (2.5, "second")]:
        ET.SubElement(c, "DataSet", timestep=str(t), file=f + ".vtu")
    ET.ElementTree(r).write(path / "series.pvd")
    return dict(
        fields={"d_s": "A", "d_t": "B"},
        time_per_frame=0.1,
        regions=[
            dict(time=2, center=[3, 0.5, 0.5], extent=10),
            dict(time=2.5, center=[4, 0, 0], extent=2),
        ],
    )


class LayerTests(unittest.TestCase):
    def test_selections(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = fixture(root)
            prepare_layers.prepare(root / "series.pvd", config, root / "cache")
            meta = json.loads((root / "cache/layers.json").read_text())
            self.assertEqual([r["frame"] for r in meta["regions"]], [1, 6])
            self.assertEqual([r["overlap"] for r in meta["frames"]], [1, 0])
            f = meta["frames"][0]
            with np.load(root / "cache" / f["file"]) as a:
                np.testing.assert_array_equal(a["cells0"], [1, 2])
                np.testing.assert_array_equal(a["cells1"], [2, 3])
                self.assertEqual(a["faces0"].shape, (8, 3))
            self.assertEqual(meta["frames"][1]["counts"], [0, 2])
            config["regions"][1]["time"] = 2.25
            with self.assertRaisesRegex(ValueError, "exact saved time"):
                prepare_layers.prepare(root / "series.pvd", config, root / "invalid")


if __name__ == "__main__":
    root = Path(sys.argv[1])
    prepare_layers.prepare(root / "series.pvd", fixture(root), root / "cache")
