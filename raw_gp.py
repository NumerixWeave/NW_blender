# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Validate one local raw-GP scalar snapshot; optionally recover a nodal VTU via tiprpo."""

import argparse
import itertools
import json
import tempfile
from pathlib import Path

import numpy as np


def load_snapshot(filename):
    with np.load(filename, allow_pickle=False) as f:

        def label(key):
            value = f[key]
            if value.shape != () or value.dtype.kind != "U" or not value.item().strip():
                raise ValueError(f"Expected a nonempty text label for {key}")
            return value.item()

        expected = {
            "schema": "nw-raw-gp-v1",
            "association": "CONSTITUTIVE_GP",
            "node_order": "VTK",
            "configuration": "reference",
        }
        if any(label(k) != v for k, v in expected.items()):
            raise ValueError("Unsupported schema, association, configuration or node ordering")
        element, rule = label("element"), label("rule")
        nv = {"HEX8": 8, "HEX20": 20}.get(element)
        ng = {"gauss-2x2x2": 8, "gauss-center": 1}.get(rule)
        if (nv, ng) not in ((8, 8), (8, 1), (20, 8)):
            raise ValueError("Unsupported constitutive quadrature for this element")
        gp = np.array(list(itertools.product((-1.0, 1.0), repeat=3))) / np.sqrt(3)
        if nv == 20:
            gp = gp[:, ::-1]
        if ng == 1:
            gp = np.zeros((1, 3))
        if "gp_weights" in f:
            weights = f["gp_weights"]
            if weights.shape != (ng,) or not np.allclose(
                weights, 8 if ng == 1 else 1, atol=1e-7, rtol=0
            ):
                raise ValueError("Recorded weights disagree with the declared quadrature")
        xyz, conn, values, reference = (f[k] for k in ("points", "cells", "values", "gp_reference"))
        if any(
            a.dtype.kind not in "ifu" or not np.isfinite(a).all() for a in (xyz, values, reference)
        ):
            raise ValueError("Expected real finite coordinates and raw scalar samples")
        if reference.shape != gp.shape or not np.allclose(reference, gp, atol=1e-7, rtol=0):
            raise ValueError("GP coordinates or tuple order disagree with the declared rule")
        if (
            xyz.ndim != 2
            or xyz.shape[1] != 3
            or conn.ndim != 2
            or conn.shape[1] != nv
            or conn.dtype.kind not in "iu"
            or not conn.size
            or conn.min() < 0
            or conn.max() >= len(xyz)
            or len(xyz) > np.iinfo(np.int32).max
            or np.any(np.diff(np.sort(conn, axis=1), axis=1) == 0)
            or np.unique(conn).size != len(xyz)
        ):
            raise ValueError(
                "Expected fully referenced VTK hexahedra with distinct valid node indices"
            )
        if values.shape != (len(conn), ng):
            raise ValueError("Expected one raw scalar per element and constitutive GP")
        return xyz, conn, values, reference, label("field"), label("unit")


def recover(snapshot, output):
    import taichi as ti
    from tiprpo.post.mesh.spr_recovery import SPRRecovery
    from tiprpo.pre.mesh.quadrature_table import QuadratureTable
    from tiprpo.pre.mesh.topology import MeshTopology

    xyz, conn, values, reference, field, unit = snapshot
    ne, nv = conn.shape
    ng = reference.shape[0]
    if ng != 8:
        raise ValueError("Recovery is verified only for eight-point constitutive samples")
    quad = QuadratureTable(nv, ng)
    if not np.allclose(reference, quad.GPs[:, :3], atol=1e-7, rtol=0):
        raise ValueError("Installed tiprpo quadrature order differs")
    xyz = xyz.astype(np.float32)
    values = values.astype(np.float32)
    if not np.isfinite(xyz).all() or not np.isfinite(values).all():
        raise ValueError("Inputs exceed tiprpo float32 range")
    for cell in conn:
        if not (np.linalg.det(np.transpose(quad.dNg, (0, 2, 1)) @ xyz[cell]) > 0).all():
            raise ValueError("Nonpositive reference Jacobian at a constitutive sample")
    topo = MeshTopology(conn, len(xyz))
    ti.init(arch=ti.cpu, offline_cache=False)
    spr = SPRRecovery(
        len(xyz),
        ne,
        nv,
        ng,
        "Linear",
        "linear_ne_unweighted",
        3.5,
        2,
        10.0,
        conn.astype(np.int32),
        xyz,
        *topo.build_node_patches_k_ring(k_ring=1),
        *topo.build_element_patches_1ring(),
        *topo.build_node_patches(),
        quad.Ng,
    )
    spr.gp_scalar.from_numpy(values)
    spr.recover()
    nodal = spr.nodal_out.to_numpy()
    if not np.isfinite(nodal).all():
        raise ValueError("tiprpo returned nonfinite nodal values")
    write_vtu(xyz, conn, nodal, field + "_SPR", unit, output, cell_constant=False)


def center_cells(snapshot, output):
    xyz, conn, values, reference, field, unit = snapshot
    if conn.shape[1] != 8 or reference.shape != (1, 3):
        raise ValueError("Cell-constant export requires reduced HEX8 with one recorded center")
    # Reference shape gradients at (0,0,0), in VTK corner order.
    signs = np.array(
        [
            [-1, -1, -1],
            [1, -1, -1],
            [1, 1, -1],
            [-1, 1, -1],
            [-1, -1, 1],
            [1, -1, 1],
            [1, 1, 1],
            [-1, 1, 1],
        ]
    )
    if not (np.linalg.det((signs.T / 8) @ xyz[conn]) > 0).all():
        raise ValueError("Nonpositive reference Jacobian at the recorded center")
    write_vtu(xyz, conn, values[:, 0], field, unit, output, cell_constant=True)


def write_vtu(xyz, conn, values, field, unit, output, cell_constant):
    import vtk
    from vtk.util.numpy_support import numpy_to_vtk

    nv = conn.shape[1]
    mesh = vtk.vtkUnstructuredGrid()
    points = vtk.vtkPoints()
    points.SetData(numpy_to_vtk(xyz, deep=True))
    mesh.SetPoints(points)
    for cell in conn:
        mesh.InsertNextCell(
            vtk.VTK_HEXAHEDRON if nv == 8 else vtk.VTK_QUADRATIC_HEXAHEDRON, nv, cell
        )
    array = numpy_to_vtk(np.ascontiguousarray(values), deep=True)
    array.SetName(field)
    array.GetInformation().Set(vtk.vtkDataArray.UNITS_LABEL(), unit)
    if cell_constant:
        mesh.GetCellData().AddArray(array)
        tag = vtk.vtkStringArray()
        tag.SetName("NW_CENTER_SAMPLE_V1")
        tag.InsertNextValue(
            json.dumps(
                dict(
                    field=field,
                    source_association="CONSTITUTIVE_GP",
                    rule="gauss-center",
                    reference_point=[0, 0, 0],
                    reference_weight=8,
                    representation="cell-local constant",
                    element="HEX8",
                )
            )
        )
        mesh.GetFieldData().AddArray(tag)
    else:
        mesh.GetPointData().AddArray(array)
    if output.suffix.lower() != ".vtu" or output.exists():
        raise ValueError("Choose a new .vtu output path")
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        staged = Path(temp) / "recovered.vtu"
        writer = vtk.vtkXMLUnstructuredGridWriter()
        writer.SetFileName(str(staged))
        writer.SetInputData(mesh)
        if writer.Write() != 1 or writer.GetErrorCode():
            raise ValueError("Could not write recovered VTU")
        output.hardlink_to(staged)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--center-cells", type=Path, metavar="OUTPUT.vtu")
    action.add_argument("--recover", type=Path, metavar="OUTPUT.vtu")
    args = parser.parse_args()
    snapshot = load_snapshot(args.snapshot)
    if args.center_cells:
        center_cells(snapshot, args.center_cells)
    if args.recover:
        recover(snapshot, args.recover)
    print(f"Validated {snapshot[2].shape} element/GP scalar array, {snapshot[4]} [{snapshot[5]}]")
