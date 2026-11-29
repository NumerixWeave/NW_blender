# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Synthetic correctness checks. NW_TIPRPO_PYTHON opts into the native adapter."""

import itertools
import json
import os
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import vtk
from vtk.util.numpy_support import numpy_to_vtk, vtk_to_numpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import assemble_parts
import prepare_pvti
import raw_gp


def snapshot(nv):
    gp = np.array(list(itertools.product([-1, 1], repeat=3))) / np.sqrt(3.0)
    if nv == 20:
        gp = gp[:, ::-1]
    cell = vtk.vtkHexahedron() if nv == 8 else vtk.vtkQuadraticHexahedron()
    points = np.array(cell.GetParametricCoords()).reshape(-1, 3)
    return dict(
        schema="nw-raw-gp-v1",
        association="CONSTITUTIVE_GP",
        element=f"HEX{nv}",
        rule="gauss-2x2x2",
        node_order="VTK",
        configuration="reference",
        unit="MPa",
        field="analytic",
        points=points,
        cells=np.arange(nv)[None, :],
        gp_reference=gp,
        values=(2 + ((gp + 1) / 2) @ [1, 3, -2])[None, :],
    )


def slabs(root, n=2, layers=2, width=3):
    top = ET.Element("VTKFile", type="PImageData")
    grid = ET.SubElement(
        top,
        "PImageData",
        WholeExtent=f"2 {2 + width} 0 {width} -1 {n * layers - 1}",
        Origin="1 2 3",
        Spacing="2 1 0.5",
    )
    for i in reversed(range(n)):
        data = vtk.vtkImageData()
        box = [2, 2 + width, 0, width, i * layers - 1, (i + 1) * layers - 1]
        data.SetExtent(box)
        data.SetOrigin(1, 2, 3)
        data.SetSpacing(2, 1, 0.5)
        size = width**2 * layers
        array = numpy_to_vtk(np.arange(i * size, (i + 1) * size, dtype=float))
        array.SetName("field")
        array.GetInformation().Set(vtk.vtkDataArray.UNITS_LABEL(), "Pa")
        data.GetCellData().AddArray(array)
        file = f"s{i}.vti"
        writer = vtk.vtkXMLImageDataWriter()
        writer.SetInputData(data)
        writer.SetFileName(str(root / file))
        assert writer.Write()
        ET.SubElement(grid, "Piece", Source=file, Extent=" ".join(map(str, box)))
    target = root / "slabs.pvti"
    ET.ElementTree(top).write(target)
    return target


class WorkflowTests(unittest.TestCase):
    def test_neighboring_center_samples(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.npz"
            data = snapshot(8)
            cube = data["points"]
            data.update(
                rule="gauss-center",
                gp_reference=np.zeros((1, 3)),
                gp_weights=[8.0],
                points=np.vstack([cube, cube[4:] + [0, 0, 1]]),  # noqa: RUF005  (array addition, not a list join)
                cells=np.array([range(8), range(4, 12)]),
                values=np.array([[-2.0], [7.0]]),
            )
            np.savez(path, **data)
            output = path.with_suffix(".vtu")
            subprocess.run(
                [sys.executable, str(ROOT / "raw_gp.py"), str(path), "--center-cells", str(output)],
                check=True,
            )
            mesh = prepare_pvti.worker.read(output)
            a = mesh.GetCellData().GetArray("analytic")
            np.testing.assert_array_equal(vtk_to_numpy(a), [-2, 7])
            self.assertEqual(a.GetInformation().Get(vtk.vtkDataArray.UNITS_LABEL()), "MPa")
            self.assertFalse(mesh.GetPointData().HasArray("analytic"))
            cmd = [
                sys.executable,
                str(ROOT / "prepare_cache.py"),
                str(output),
                "--output",
                str(Path(tmp) / "cache"),
                "--field",
                "analytic",
                "--association",
                "CELL",
                "--mode",
                "slice",
                "--axis",
                "X",
            ]
            meta = json.loads(subprocess.check_output(cmd))
            self.assertEqual(meta["source_quadrature"]["source_association"], "CONSTITUTIVE_GP")
            self.assertEqual(meta["field_unit"]["label"], "MPa")
            with np.load(Path(tmp) / "cache" / meta["frames"][0]["file"]) as frame:
                np.testing.assert_array_equal(np.unique(frame["values"]), [-2, 7])
            rejected = subprocess.run(
                [*cmd, "--mode", "isosurface"], capture_output=True, text=True
            )
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn("cell-local constants", rejected.stderr)
            for changes in [
                dict(gp_weights=[1]),
                dict(rule="gauss-2x2x2"),
                dict(gp_reference=[[0, 0, 0.5]]),
                dict(association="POINT"),
            ]:
                np.savez(path, **(data | changes))
                with self.assertRaises(ValueError):
                    raw_gp.load_snapshot(path)

    def test_contract(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "input.npz"
            for n in (8, 20):
                fields = snapshot(n)
                np.savez(path, **fields)
                raw_gp.load_snapshot(path)
                for change in [
                    dict(gp_reference=fields["gp_reference"][::-1]),
                    dict(rule="gauss-3x3x3"),
                    dict(association="CELL"),
                    dict(values=np.ones((1, 1))),
                ]:
                    np.savez(path, **(fields | change))
                    with self.assertRaises(ValueError):
                        raw_gp.load_snapshot(path)

    @unittest.skipUnless(os.getenv("NW_TIPRPO_PYTHON"), "Optional native tiprpo environment")
    def test_upstream_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            for n in (8, 20):
                fields = snapshot(n)
                p = Path(tmp) / "raw.npz"
                np.savez(p, **fields)
                output = Path(tmp) / f"hex{n}.vtu"
                subprocess.run(
                    [
                        os.environ["NW_TIPRPO_PYTHON"],
                        "-B",
                        str(ROOT / "raw_gp.py"),
                        str(p),
                        "--recover",
                        str(output),
                    ],
                    check=True,
                )
                mesh = prepare_pvti.worker.read(output)
                a = mesh.GetPointData().GetArray("analytic_SPR")
                np.testing.assert_allclose(
                    vtk_to_numpy(a), 2 + fields["points"] @ [1, 3, -2], atol=2e-5
                )
                self.assertEqual(a.GetInformation().Get(vtk.vtkDataArray.UNITS_LABEL()), "MPa")

    def test_partition_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = slabs(root)
            cmd = [
                sys.executable,
                str(ROOT / "prepare_pvti.py"),
                str(source),
                "--output",
                str(root / "cache"),
                "--field",
                "field",
                "--field-unit",
                "custom",
            ]
            meta = json.loads(subprocess.check_output(cmd))
            self.assertEqual(
                meta["field_unit"], dict(label="custom", declared="Pa", source="override")
            )
            self.assertEqual(meta["bounds"], [5, 11, 2, 5, 2.5, 4.5])
            with np.load(root / "cache" / meta["frames"][0]["file"]) as f:
                np.testing.assert_array_equal(f["volume"], np.arange(36))
                self.assertTrue(f["mask"].all())

    def test_partition_refusals(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = slabs(root)
            original = source.read_text()
            for changed in [
                original.replace('0 3 1 3"', '0 3 0 3"'),
                original.replace("<PImageData ", '<PImageData GhostLevel="1" '),
                original.replace("s1.vti", "../s1.vti"),
                original.replace("s1.vti", "https://host/s1.vti"),
                original.replace("s1.vti", "C:/s1.vti"),
            ]:
                source.write_text(changed)
                with self.assertRaises(ValueError):
                    prepare_pvti.partition(source)
            with tempfile.TemporaryDirectory() as outside:
                target = Path(outside) / "real.vti"
                target.touch()
                (root / "escape.vti").symlink_to(target)
                source.write_text(original.replace("s1.vti", "escape.vti"))
                with self.assertRaises(ValueError):
                    prepare_pvti.partition(source)

    def test_pvtu_shared_face(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for i in range(2):
                mesh = vtk.vtkUnstructuredGrid()
                points = vtk.vtkPoints()
                for x, y, z in [
                    (0, 0, 0),
                    (1, 0, 0),
                    (1, 1, 0),
                    (0, 1, 0),
                    (0, 0, 1),
                    (1, 0, 1),
                    (1, 1, 1),
                    (0, 1, 1),
                ]:
                    points.InsertNextPoint(x, y, z + i)
                mesh.SetPoints(points)
                mesh.InsertNextCell(vtk.VTK_HEXAHEDRON, 8, list(range(8)))
                for attrs, ids in [
                    (mesh.GetPointData(), range(4 * i, 4 * i + 8)),
                    (mesh.GetCellData(), [i]),
                ]:
                    arr = vtk.vtkIdTypeArray()
                    arr.SetName("global_ids")
                    for val in ids:
                        arr.InsertNextValue(val)
                    attrs.SetGlobalIds(arr)
                field = numpy_to_vtk(np.array([3.0 + i]))
                field.SetName("stress")
                field.GetInformation().Set(vtk.vtkDataArray.UNITS_LABEL(), "Pa")
                mesh.GetCellData().AddArray(field)
                writer = vtk.vtkXMLUnstructuredGridWriter()
                writer.SetFileName(str(root / f"{i}.vtu"))
                writer.SetInputData(mesh)
                self.assertEqual(writer.Write(), 1)
            path = root / "pair.pvtu"
            path.write_text(
                '<VTKFile type="PUnstructuredGrid"><PUnstructuredGrid>'
                '<Piece Source="0.vtu"/><Piece Source="1.vtu"/></PUnstructuredGrid></VTKFile>'
            )
            merged = prepare_pvti.worker.read(path)
            self.assertEqual(merged.GetNumberOfPoints(), 12)
            self.assertEqual(merged.GetNumberOfCells(), 2)
            boundary = vtk.vtkDataSetSurfaceFilter()
            boundary.SetInputData(merged)
            boundary.Update()
            self.assertEqual(boundary.GetOutput().GetNumberOfCells(), 10)
            field = merged.GetCellData().GetArray("stress")
            np.testing.assert_array_equal(vtk_to_numpy(field), [3, 4])
            self.assertEqual(field.GetInformation().Get(vtk.vtkDataArray.UNITS_LABEL()), "Pa")
            pvd = root / "parts.pvd"
            pvd.write_text(
                '<VTKFile type="Collection"><Collection>'
                + "".join(
                    f'<DataSet timestep="{t}" group="mesh" part="{p}" file="{p}.vtu"/>'
                    for t in (4, 2)
                    for p in (1, 0)
                )
                + "</Collection></VTKFile>"
            )
            assemble_parts.assemble(pvd, root / "assembled")
            entries = prepare_pvti.worker.sources(root / "assembled/series.pvd")
            self.assertEqual([t for _, t in entries], [2, 4])
            for file, _ in entries:
                assembled = prepare_pvti.worker.read(file)
                self.assertEqual(assembled.GetNumberOfPoints(), 12)
                np.testing.assert_array_equal(
                    vtk_to_numpy(assembled.GetCellData().GetArray("stress")), [3, 4]
                )
            ghost = numpy_to_vtk(np.array([1], dtype=np.uint8))
            ghost.SetName("vtkGhostType")
            mesh.GetCellData().AddArray(ghost)
            writer.Write()
            with self.assertRaisesRegex(ValueError, "ghost flags"):
                assemble_parts.assemble(pvd, root / "unsupported")
            self.assertFalse((root / "unsupported").exists())
            mesh.GetCellData().RemoveArray("vtkGhostType")
            points.SetPoint(0, 9, 9, 9)
            points.Modified()
            writer.Write()
            with self.assertRaisesRegex(ValueError, "inconsistent"):
                prepare_pvti.worker.read(path)

    def test_two_contours_and_saved_time_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            slabs(root)
            source = root / "series.pvd"
            source.write_text(
                '<VTKFile type="Collection"><Collection>'
                + "".join(f'<DataSet timestep="{t}" file="s0.vti"/>' for t in (0, 2, 2.5))
                + "</Collection></VTKFile>"
            )
            cmd = [
                sys.executable,
                str(ROOT / "prepare_cache.py"),
                str(source),
                "--output",
                str(root / "out"),
                "--field",
                "field",
                "--association",
                "CELL",
                "--mode",
                "isosurface",
                "--iso-value",
                "5",
                "--second-iso",
                "10",
                "--time-window",
                "1",
                "3",
                "--time-step",
                ".1",
            ]
            meta = json.loads(subprocess.check_output(cmd))
            self.assertEqual(meta["times"], [2, 2.5])
            self.assertEqual(meta["playback"]["start_frames"], [1, 6])
            self.assertEqual(meta["field_unit"], dict(label="Pa", declared="Pa", source="VTK"))
            with np.load(root / "out" / meta["frames"][0]["file"]) as f:
                np.testing.assert_allclose(np.unique(f["values"]), [5, 10])
