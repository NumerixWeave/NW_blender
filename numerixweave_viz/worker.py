# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""External VTK reader/cache builder. Run with a Python containing vtk and numpy."""

import argparse
import json
import math
import sys
import xml.etree.ElementTree as ET
from fractions import Fraction
from itertools import pairwise
from pathlib import Path, PureWindowsPath

import numpy as np
import vtk
from vtk.util.numpy_support import numpy_to_vtk, vtk_to_numpy

SCHEMA_VERSION = 1


def local_entry(parent, name, suffixes):
    if (
        not name
        or PureWindowsPath(name).drive
        or ":" in name
        or chr(92) in name
        or Path(name).is_absolute()
        or ".." in Path(name).parts
    ):
        raise ValueError("Manifest entries must be local relative paths inside the manifest folder")
    parent = parent.resolve()
    path = (parent / name).resolve()
    if not path.is_relative_to(parent) or path.suffix.lower() not in suffixes or not path.is_file():
        raise ValueError(f"Missing or unsupported local manifest entry: {name}")
    return path


def sources(filename):
    source = Path(filename).expanduser().resolve()
    if not source.is_file():
        raise ValueError(f"Input file does not exist: {source}")
    if source.suffix.lower() in (".vti", ".vtu", ".pvtu"):
        return [(source, None)]
    if source.suffix.lower() != ".pvd":
        raise ValueError("Choose a .vti, .vtu, .pvtu or .pvd file")
    root = ET.parse(source).getroot()
    if root.tag != "VTKFile" or root.get("type") != "Collection":
        raise ValueError("Not a VTK Collection PVD")
    result = []
    for item in root.findall("./Collection/DataSet"):
        name = item.get("file", "")
        if item.get("group", "") or item.get("part", "0") not in ("", "0"):
            raise ValueError("Partitioned/grouped PVD collections are not supported")
        path = local_entry(source.parent, name, (".vti", ".vtu", ".pvtu"))
        time = float(item.get("timestep", "nan"))
        if not math.isfinite(time):
            raise ValueError("Every PVD entry must have a finite timestep")
        result.append((path, time))
    if not result:
        raise ValueError("PVD contains no datasets")
    if any(b[1] <= a[1] for a, b in pairwise(result)):
        raise ValueError(
            "PVD times must be strictly increasing; duplicate/partitioned or unsorted times are unsupported"
        )
    return result


def read_pvtu(path):
    root = ET.parse(path).getroot()
    parallel = root.find("PUnstructuredGrid")
    if root.tag != "VTKFile" or root.get("type") != "PUnstructuredGrid" or parallel is None:
        raise ValueError("Expected PUnstructuredGrid")
    if int(parallel.get("GhostLevel", 0)) != 0:
        raise ValueError("PVTU ghost layers are unsupported")
    paths = [
        local_entry(path.parent, node.get("Source"), (".vtu",))
        for node in parallel.findall("Piece")
    ]
    return merge_vtu_pieces(paths)


def merge_vtu_pieces(paths):
    if not paths or len(set(paths)) != len(paths):
        raise ValueError("Expected distinct local VTU pieces")
    merged = vtk.vtkAppendFilter()
    merged.MergePointsOn()
    points, cells, topology = {}, set(), set()
    schema = None
    key = vtk.vtkDataArray.UNITS_LABEL()
    for piece in paths:
        data = read(piece)
        attrs = (data.GetPointData(), data.GetCellData())
        counts = (data.GetNumberOfPoints(), data.GetNumberOfCells())
        ids = []
        arrays = []
        signature = []
        for attributes, count in zip(attrs, counts):
            global_ids = attributes.GetGlobalIds()
            if global_ids is None or not isinstance(global_ids, vtk.vtkIdTypeArray):
                raise ValueError("PVTU needs active vtkIdType global IDs for points and cells")
            group = {}
            for i in range(attributes.GetNumberOfArrays()):
                arr = attributes.GetArray(i)
                if arr is None or not arr.GetName() or arr.GetNumberOfTuples() != count:
                    raise ValueError("PVTU requires named numeric arrays aligned with geometry")
                group[arr.GetName()] = arr
            ghost = attributes.GetArray("vtkGhostType")
            if ghost is not None and vtk_to_numpy(ghost).any():
                raise ValueError("PVTU ghost flags are unsupported")
            signature.append(
                (
                    global_ids.GetName(),
                    sorted(
                        (
                            name,
                            arr.GetDataType(),
                            arr.GetNumberOfComponents(),
                            arr.GetInformation().Get(key),
                        )
                        for name, arr in group.items()
                    ),
                )
            )
            identity = vtk_to_numpy(global_ids)
            if (
                identity.shape != (count,)
                or len(np.unique(identity)) != count
                or identity.min() < 0
            ):
                raise ValueError("Invalid global IDs within a piece")
            ids.append(identity)
            arrays.append(group)
        if schema is not None and signature != schema:
            raise ValueError("PVTU field declarations, units or ID names differ between pieces")
        schema = signature
        xyz = vtk_to_numpy(data.GetPoints().GetData())
        if not np.isfinite(xyz).all():
            raise ValueError("Nonfinite mesh geometry")
        values = [vtk_to_numpy(arr) for _, arr in sorted(arrays[0].items())]
        for i, gid in enumerate(ids[0]):
            record = (tuple(xyz[i]), tuple(a[i].tobytes() for a in values))
            if gid in points and record != points[gid]:
                raise ValueError("Shared global point has inconsistent coordinates or data")
            points[gid] = record
        for i, gid in enumerate(ids[1]):
            cell = data.GetCell(i)
            nodes = tuple(
                sorted(int(ids[0][cell.GetPointId(k)]) for k in range(cell.GetNumberOfPoints()))
            )
            identity = (cell.GetCellType(), nodes)
            if gid in cells or identity in topology:
                raise ValueError("Duplicate global cell or connectivity across pieces")
            cells.add(gid)
            topology.add(identity)
        merged.AddInputData(data)
    merged.Update()
    data = merged.GetOutput()
    if data.GetNumberOfPoints() != len(points) or data.GetNumberOfCells() != len(cells):
        raise ValueError("VTK did not preserve the global-ID partition topology")
    for attributes, (_, fields) in zip((data.GetPointData(), data.GetCellData()), schema):
        for name, _, _, unit in fields:
            arr = attributes.GetArray(name)
            if arr is None:
                raise ValueError(f"VTK discarded partition field {name}")
            if unit:
                arr.GetInformation().Set(key, unit)
    return data


def read(path):
    if path.suffix.lower() == ".pvtu":
        return read_pvtu(path)
    reader = (
        vtk.vtkXMLImageDataReader()
        if path.suffix.lower() == ".vti"
        else vtk.vtkXMLUnstructuredGridReader()
    )
    errors = []
    reader.AddObserver(vtk.vtkCommand.ErrorEvent, lambda *args: errors.append("VTK reader error"))
    reader.SetFileName(str(path))
    reader.Update()
    data = reader.GetOutput()
    if (
        errors
        or reader.GetErrorCode()
        or data.GetNumberOfPoints() == 0
        or data.GetNumberOfCells() == 0
    ):
        raise ValueError(f"Cannot read a nonempty dataset: {path}")
    return data


def field_list(data):
    fields = []
    for association, attrs in [("CELL", data.GetCellData()), ("POINT", data.GetPointData())]:
        for i in range(attrs.GetNumberOfArrays()):
            array = attrs.GetArray(i)
            if array is not None and array.GetName():
                fields.append(
                    {
                        "name": array.GetName(),
                        "association": association,
                        "components": array.GetNumberOfComponents(),
                    }
                )
    return fields


def metadata(data):
    result = {
        "bounds": list(data.GetBounds()),
        "points": data.GetNumberOfPoints(),
        "cells": data.GetNumberOfCells(),
        "fields": field_list(data),
    }
    if isinstance(data, vtk.vtkImageData):
        result.update(
            dimensions=list(data.GetDimensions()),
            spacing=list(data.GetSpacing()),
            origin=list(data.GetOrigin()),
        )
    result.update(element_metadata(data))
    return result


def warnings_for(data):
    warnings = [
        "Coordinates and PVD times are source/model units; no SI conversion is applied.",
        "Geometry is used as stored; no displacement warp is applied.",
    ]
    if isinstance(data, vtk.vtkImageData) and data.GetDimensions()[2] == 2:
        warnings.append(
            "One-cell-thick Z slab: thickness is retained, not interpreted as physical thickness. Use a Z slice for a flat XY view."
        )
    return warnings


def inspect(filename):
    entries = sources(filename)
    datasets = [metadata(read(path)) for path, _ in entries]
    first = datasets[0]
    fields = [f for f in first["fields"] if all(f in m["fields"] for m in datasets)]
    return dict(
        first,
        schema_version=SCHEMA_VERSION,
        source=str(Path(filename).resolve()),
        fields=fields,
        frame_count=len(entries),
        times=[t for _, t in entries],
        frames=[
            dict(index=i, file=str(path), time=time, **m)
            for i, ((path, time), m) in enumerate(zip(entries, datasets))
        ],
        warnings=warnings_for(read(entries[0][0])),
    )


def scalar_values(array, component):
    values = vtk_to_numpy(array).astype(np.float64)
    if not np.isfinite(values).all():
        raise ValueError(
            "Selected field contains NaN or infinity; clean or mask the source explicitly before rendering"
        )
    if values.ndim == 1:
        values = values[:, None]
    if component == "dominant":
        maximum = values.max(axis=1, keepdims=True)
        return np.argmax(values >= maximum - 1e-9, axis=1).astype(float)
    if component == "magnitude":
        return np.linalg.norm(values, axis=1)
    try:
        index = int(component)
    except ValueError:
        raise ValueError("Component must be a zero-based integer, magnitude, or dominant") from None
    if not 0 <= index < values.shape[1]:
        raise ValueError(f"Component {index} outside 0..{values.shape[1] - 1}")
    return values[:, index]


def von_mises(array, layout):
    """Equivalent stress of a declared symmetric Cauchy stress, at source tuples."""
    stress = vtk_to_numpy(array).astype(np.float64)
    if not np.isfinite(stress).all():
        raise ValueError("Stress contains nonfinite values")
    if layout == "row-major-9" and array.GetNumberOfComponents() == 9:
        matrix = stress.reshape(-1, 3, 3)
        if not np.allclose(matrix, matrix.transpose(0, 2, 1), rtol=1e-6, atol=0):
            raise ValueError("Row-major Cauchy stress must be symmetric")
        xx, yy, zz = stress[:, 0], stress[:, 4], stress[:, 8]
        xy, xz, yz = stress[:, 1], stress[:, 2], stress[:, 5]
    elif layout == "xx-yy-zz-xy-xz-yz" and array.GetNumberOfComponents() == 6:
        xx, yy, zz, xy, xz, yz = stress.T
    else:
        raise ValueError("Stress component count does not match the declared layout")
    result = np.sqrt(
        ((xx - yy) ** 2 + (yy - zz) ** 2 + (zz - xx) ** 2) / 2 + 3 * (xy**2 + xz**2 + yz**2)
    )
    if not np.isfinite(result).all():
        raise ValueError("Equivalent stress exceeds the finite numerical range")
    return result


def conversion_input(path, args):
    data = read(path)
    warp = getattr(args, "warp_field", "")
    scale = getattr(args, "warp_scale", None)
    if bool(warp) != (scale is not None):
        raise ValueError("Provide both a point displacement field and signed warp scale")
    if warp:
        if not isinstance(data, vtk.vtkUnstructuredGrid) or not math.isfinite(scale):
            raise ValueError("Warp requires a VTU mesh and a finite signed scale")
        displacement = data.GetPointData().GetArray(warp)
        if (
            displacement is None
            or displacement.GetNumberOfComponents() != 3
            or displacement.GetNumberOfTuples() != data.GetNumberOfPoints()
        ):
            raise ValueError("Warp requires a three-component POINT vector per mesh point")
        delta = vtk_to_numpy(displacement)
        xyz = vtk_to_numpy(data.GetPoints().GetData()).astype(np.float64) + scale * delta.astype(
            np.float64
        )
        if not np.isfinite(xyz).all():
            raise ValueError("Warp produced nonfinite coordinates")
        points = vtk.vtkPoints()
        points.SetData(numpy_to_vtk(xyz, deep=True))
        data.SetPoints(points)

    attrs = data.GetCellData() if args.association == "CELL" else data.GetPointData()
    array = attrs.GetArray(args.field)
    if array is None:
        raise ValueError(f"{args.association} field {args.field!r} absent in {path.name}")
    key = vtk.vtkDataArray.UNITS_LABEL()
    declared = array.GetInformation().Get(key) if array.GetInformation().Has(key) else None
    override = getattr(args, "field_unit", "")
    unit = {
        "label": override or declared,
        "source": "override" if override else ("VTK" if declared else "unknown"),
        "declared": declared,
    }
    if args.component == "dominant":
        unit = {"label": None, "source": "categorical", "declared": declared}
    layout = getattr(args, "von_mises", None)
    if layout:
        if args.component != "0":
            raise ValueError("Select component 0 for derived scalar von Mises stress")
        scalar = numpy_to_vtk(von_mises(array, layout), deep=True)
        scalar.SetName(args.field)
        attrs.AddArray(scalar)
    return data, unit


def geometry(data, args):
    iso = args.mode == "isosurface"
    if iso:
        attrs = data.GetCellData() if args.association == "CELL" else data.GetPointData()
        values = scalar_values(attrs.GetArray(args.field), args.component)
        scalar = numpy_to_vtk(values, deep=True)
        scalar.SetName("__NW_SCALAR")
        attrs.AddArray(scalar)
        attrs.SetActiveScalars("__NW_SCALAR")
        if args.association == "CELL":
            averaging = vtk.vtkCellDataToPointData()
            averaging.SetInputData(data)
            averaging.Update()
            data = averaging.GetOutput()
        extractor = vtk.vtkContourFilter()
        extractor.SetInputArrayToProcess(
            0, 0, 0, vtk.vtkDataObject.FIELD_ASSOCIATION_POINTS, "__NW_SCALAR"
        )
        extractor.SetValue(0, args.iso_value)
        upper = getattr(args, "second_iso", None)
        if upper is not None:
            extractor.SetValue(1, upper)
    elif args.mode == "slice":
        bounds = data.GetBounds()
        axis = "XYZ".index(args.axis)
        center = [(bounds[2 * i] + bounds[2 * i + 1]) / 2 for i in range(3)]
        center[axis] = bounds[2 * axis] + args.fraction * (bounds[2 * axis + 1] - bounds[2 * axis])
        normal = [0, 0, 0]
        normal[axis] = 1
        plane = vtk.vtkPlane()
        plane.SetOrigin(*center)
        plane.SetNormal(*normal)
        extractor = vtk.vtkCutter()
        extractor.SetCutFunction(plane)
    else:
        extractor = vtk.vtkDataSetSurfaceFilter()
        extractor.SetNonlinearSubdivisionLevel(getattr(args, "surface_subdivisions", 1))
    extractor.SetInputData(data)
    extractor.Update()
    triangles = vtk.vtkTriangleFilter()
    triangles.SetInputConnection(extractor.GetOutputPort())
    triangles.PassLinesOff()
    triangles.PassVertsOff()
    triangles.Update()
    output = triangles.GetOutput()
    if output.GetNumberOfPolys() == 0 and iso:
        return np.empty((0, 3)), np.empty((0, 3), dtype=np.int32), np.empty((0, 3))
    if output.GetNumberOfPolys() == 0:
        raise ValueError(
            "Chosen view produced no triangles. For a slice choose a fraction strictly inside (0,1)."
        )
    vertices = vtk_to_numpy(output.GetPoints().GetData()).astype(np.float64)
    connectivity = vtk_to_numpy(output.GetPolys().GetData()).reshape(-1, 4)
    if not np.all(connectivity[:, 0] == 3):
        raise ValueError("Triangulation failed")
    faces = connectivity[:, 1:].astype(np.int32)
    if not np.isfinite(vertices).all():
        raise ValueError("Geometry contains NaN or infinity")
    if iso:
        return vertices, faces, vtk_to_numpy(output.GetPointData().GetArray("__NW_SCALAR"))[faces]
    attrs = output.GetCellData() if args.association == "CELL" else output.GetPointData()
    array = attrs.GetArray(args.field)
    if array is None:
        raise ValueError("VTK extraction did not preserve selected field")
    values = scalar_values(array, args.component)
    corners = np.repeat(values[:, None], 3, axis=1) if args.association == "CELL" else values[faces]
    if len(corners) != len(faces):
        raise ValueError("Scalar/triangle count mismatch")
    return vertices, faces, corners


def volume_metadata(data, association, sample_vti_points=False):
    if not isinstance(data, vtk.vtkImageData) or association not in ("POINT", "CELL"):
        raise ValueError("VTI volume metadata requires image data and a POINT or CELL association")
    if association == "POINT" and not sample_vti_points:
        raise ValueError("VTI POINT volume requires explicit --sample-vti-points opt-in")
    direction = data.GetDirectionMatrix()
    if any(
        abs(direction.GetElement(i, j) - float(i == j)) > 1e-12 for i in range(3) for j in range(3)
    ):
        raise ValueError(
            "Volume rendering requires axis-aligned VTI geometry (identity direction matrix)"
        )
    dims = [n - 1 for n in data.GetDimensions()]
    spacing = list(data.GetSpacing())
    if min(dims) <= 0 or min(spacing) <= 0:
        raise ValueError(
            "Volume rendering requires three nonzero cell dimensions and positive spacing"
        )
    b = list(data.GetBounds())
    return dict(
        dimensions=dims,
        spacing=spacing,
        origin=[b[0], b[2], b[4]],
        bounds=b,
        source_origin=list(data.GetOrigin()),
        extent=list(data.GetExtent()),
    )


def element_metadata(data):
    if not isinstance(data, vtk.vtkUnstructuredGrid):
        return {}
    types, counts = np.unique(vtk_to_numpy(data.GetCellTypesArray()), return_counts=True)
    orders = {
        vtk.VTK_TETRA: 1,
        vtk.VTK_HEXAHEDRON: 1,
        vtk.VTK_QUADRATIC_TETRA: 2,
        vtk.VTK_QUADRATIC_HEXAHEDRON: 2,
    }
    cells = [
        {
            "vtk_id": int(t),
            "vtk_name": vtk.vtkCellTypes.GetClassNameFromTypeId(int(t)),
            "count": int(n),
            "geometric_order": orders.get(int(t), "unknown"),
        }
        for t, n in zip(types, counts)
    ]
    return {
        "vtk_cell_types": cells,
        "point_interpolation": "native VTK shape functions for each actual cell type",
        "cell_interpolation": "constant within containing cell (no inferred Gauss-point recovery)",
    }


def volume_plan(data, args):
    if isinstance(data, vtk.vtkImageData):
        info = volume_metadata(data, args.association, getattr(args, "sample_vti_points", False))
        if args.association == "POINT" and args.component == "dominant":
            raise ValueError("Dominant phase IDs cannot be averaged at voxel centers")
        info["resampling"] = (
            "trilinear scalar sampling at VTI cell centers"
            if args.association == "POINT"
            else "none; original VTI cell samples"
        )
        info.update(sample_location="voxel centers", source_association=args.association)
    else:
        if args.association == "POINT" and args.component == "dominant":
            raise ValueError(
                "VTU POINT volume cannot interpolate categorical dominant-phase IDs; choose a continuous phase component instead"
            )
        if not getattr(args, "resample_vtu", False):
            raise ValueError("VTU volume requires explicit --resample-vtu opt-in")
        types = vtk.vtkCellTypes()
        data.GetCellTypes(types)
        unsupported = [
            types.GetCellType(i)
            for i in range(types.GetNumberOfTypes())
            if types.GetCellType(i)
            not in (
                vtk.VTK_TETRA,
                vtk.VTK_HEXAHEDRON,
                vtk.VTK_QUADRATIC_TETRA,
                vtk.VTK_QUADRATIC_HEXAHEDRON,
            )
        ]
        if unsupported:
            raise ValueError(
                f"VTU volume supports TET4/TET10 and HEX8/HEX20 only; unsupported cell types: {unsupported}"
            )
        dims = list(getattr(args, "volume_resolution", (128, 128, 128)))
        b = list(data.GetBounds())
        if (
            len(dims) != 3
            or min(dims) < 1
            or not np.isfinite(b).all()
            or any(b[2 * i + 1] <= b[2 * i] for i in range(3))
        ):
            raise ValueError(
                "VTU volume needs positive three-axis resolution and nondegenerate finite bounds"
            )
        spacing = [(b[2 * i + 1] - b[2 * i]) / dims[i] for i in range(3)]
        info = dict(
            dimensions=dims,
            spacing=spacing,
            origin=[b[0], b[2], b[4]],
            bounds=b,
            resampling=(
                "containing-cell constant; no cell averaging"
                if args.association == "CELL"
                else "point scalar shape-function interpolation"
            ),
            sample_location="voxel centers",
            source_association=args.association,
        )
        info.update(element_metadata(data))
    voxels = math.prod(info["dimensions"])
    max_voxels = getattr(args, "max_voxels", 16777216)
    memory_mib = getattr(args, "memory_mib", 2048.0)
    if max_voxels < 1 or not math.isfinite(memory_mib) or memory_mib <= 0:
        raise ValueError("max-voxels and memory-mib must be positive finite limits")
    # Conservative estimate includes scalar copies, probe output, mask, coordinates,
    # cache compression buffers and source copies/locator. Not a process RSS cap.
    estimated = voxels * 128 + int(data.GetActualMemorySize()) * 1024 * 4 + 64 * 1024**2
    if voxels > max_voxels:
        raise ValueError(
            f"Volume needs {voxels} voxels, exceeding --max-voxels {max_voxels}; lower resolution"
        )
    if estimated > memory_mib * 1024**2:
        raise ValueError(
            f"Estimated volume working memory {estimated / 1024**2:.1f} MiB exceeds --memory-mib {memory_mib:g}; lower resolution"
        )
    info.update(
        voxel_count=voxels,
        estimated_working_memory_mib=estimated / 1024**2,
        mask_required=True,
        mask_array="mask",
        max_voxels=max_voxels,
        memory_mib=memory_mib,
        memory_estimate_basis="128 bytes/voxel + 4x VTK source storage + 64 MiB; preflight estimate, not an OS RSS cap",
    )
    return info


def volume_arrays(data, args, info):
    attrs = data.GetCellData() if args.association == "CELL" else data.GetPointData()
    values = scalar_values(attrs.GetArray(args.field), args.component)
    if isinstance(data, vtk.vtkImageData):
        if args.association == "POINT":
            nx, ny, nz = info["dimensions"]
            grid = values.reshape(data.GetDimensions(), order="F")
            centers = np.zeros((nx, ny, nz), dtype=np.float64, order="F")
            for dx in (0, 1):
                for dy in (0, 1):
                    for dz in (0, 1):
                        centers += grid[dx : dx + nx, dy : dy + ny, dz : dz + nz] * 0.125
            values = centers.ravel(order="F")
        return values, np.ones(len(values), dtype=bool)
    # Keep only the reduced scalar: prevents same-name point/cell array ambiguity
    # and keeps output memory independent of unused source fields.
    source = vtk.vtkUnstructuredGrid()
    source.ShallowCopy(data)
    source.GetPointData().Initialize()
    source.GetCellData().Initialize()
    scalar = numpy_to_vtk(values, deep=True)
    scalar.SetName("__NW_VOLUME_SCALAR")
    dest = source.GetCellData() if args.association == "CELL" else source.GetPointData()
    dest.AddArray(scalar)
    grid = vtk.vtkImageData()
    grid.SetDimensions(*info["dimensions"])
    grid.SetSpacing(*info["spacing"])
    grid.SetOrigin(*[info["origin"][i] + 0.5 * info["spacing"][i] for i in range(3)])
    probe = vtk.vtkProbeFilter()
    probe.SetInputData(grid)
    probe.SetSourceData(source)
    probe.SetComputeTolerance(False)
    probe.SetTolerance(1e-12 * max(info["spacing"]))
    probe.Update()
    attrs = probe.GetOutput().GetPointData()
    sampled = attrs.GetArray("__NW_VOLUME_SCALAR")
    valid = attrs.GetArray("vtkValidPointMask")
    if sampled is None or valid is None:
        raise ValueError("VTK probing did not produce scalar values and validity mask")
    mask = vtk_to_numpy(valid).astype(bool)
    result = vtk_to_numpy(sampled).astype(np.float64)
    # Preserve strict-probe successes. Automatic tolerance proposes candidates
    # only; its sampled values and validity are never trusted as final results.
    missing = np.flatnonzero(~mask)
    if missing.size:
        probe.SetComputeTolerance(True)
        probe.Update()
        candidates = vtk_to_numpy(probe.GetOutput().GetPointData().GetArray("vtkValidPointMask"))
        missing = missing[candidates[missing] != 0]
    if missing.size:
        locator = vtk.vtkStaticCellLocator()
        locator.SetDataSet(source)
        locator.BuildLocator()
        cell = vtk.vtkGenericCell()
        closest, pcoords = [0.0] * 3, [0.0] * 3
        subid, dist2 = vtk.reference(0), vtk.reference(0.0)
        weights = [0.0] * 20
        for index in missing:
            point = grid.GetPoint(int(index))
            cell_id = locator.FindCell(point)
            if cell_id < 0:
                continue
            source.GetCell(cell_id, cell)
            if cell.EvaluatePosition(point, closest, subid, pcoords, dist2, weights) != 1:
                continue
            # VTK status==1 alone can accept pcoords just outside an element.
            # Enforce its reference domain with a fixed roundoff allowance only.
            if not all(math.isfinite(p) and p >= -1e-12 for p in pcoords):
                continue
            kind = source.GetCellType(cell_id)
            if kind in (vtk.VTK_HEXAHEDRON, vtk.VTK_QUADRATIC_HEXAHEDRON):
                if any(p > 1.0 + 1e-12 for p in pcoords):
                    continue
            elif kind in (vtk.VTK_TETRA, vtk.VTK_QUADRATIC_TETRA):
                if sum(pcoords) > 1.0 + 1e-12:
                    continue
            else:
                continue
            if args.association == "CELL":
                result[index] = values[cell_id]
            else:
                result[index] = sum(
                    weights[j] * values[cell.GetPointId(j)] for j in range(cell.GetNumberOfPoints())
                )
            mask[index] = True
    result[~mask] = 0.0
    if not np.isfinite(result[mask]).all():
        raise ValueError("VTK probing produced nonfinite values inside source domain")
    return result, mask


def playback_schedule(times, time_step):
    """Map saved times to the first Blender frame at or after each sample."""
    if not math.isfinite(time_step) or time_step <= 0:
        raise ValueError("Time per timeline frame must be positive and finite")
    if not times or any(t is None or not math.isfinite(t) for t in times):
        raise ValueError("Physical-time playback requires known finite PVD times")
    step = Fraction(str(time_step))
    start = Fraction(str(times[0]))
    frames = [1 + math.ceil((Fraction(str(t)) - start) / step) for t in times]
    if any(b <= a for a, b in pairwise(frames)):
        raise ValueError("Saved samples share a timeline frame; use a smaller time step")
    if frames[-1] > 1048574:
        raise ValueError("Schedule exceeds the Blender timeline; use a larger time step")
    return {"time_per_frame": time_step, "start_frames": frames, "mode": "hold"}


def center_provenance(data, args):
    tag = data.GetFieldData().GetAbstractArray("NW_CENTER_SAMPLE_V1")
    if tag is None:
        return None
    if not isinstance(tag, vtk.vtkStringArray) or tag.GetNumberOfValues() != 1:
        raise ValueError("Invalid reduced Hex8 field metadata")
    meta = json.loads(tag.GetValue(0))
    if meta.get("field") != args.field or args.association != "CELL":
        return None
    if (
        meta.get("source_association") != "CONSTITUTIVE_GP"
        or meta.get("element") != "HEX8"
        or meta.get("rule") != "gauss-center"
        or meta.get("reference_point") != [0, 0, 0]
        or meta.get("reference_weight") != 8
        or meta.get("representation") != "cell-local constant"
        or not isinstance(data, vtk.vtkUnstructuredGrid)
        or not np.all(vtk_to_numpy(data.GetCellTypesArray()) == vtk.VTK_HEXAHEDRON)
    ):
        raise ValueError("Inconsistent reduced Hex8 metadata")
    if args.mode == "isosurface":
        raise ValueError(
            "Center samples are cell-local constants. Use surface, slice or CELL volume."
        )
    return meta


def convert(args):
    if not 0 <= getattr(args, "surface_subdivisions", 1) <= 3:
        raise ValueError("surface-subdivisions must be in 0..3")
    if not 0 <= args.fraction <= 1:
        raise ValueError("Slice fraction must be between 0 and 1")
    if (args.range_min is None) != (args.range_max is None):
        raise ValueError("Supply both range-min and range-max or neither")
    if not math.isfinite(getattr(args, "iso_value", 0.5)):
        raise ValueError("Isovalue must be finite")
    if args.mode == "isosurface" and args.component == "dominant":
        raise ValueError(
            "Isosurfaces of categorical dominant-phase labels are not meaningful; choose a continuous phase component instead"
        )
    upper = getattr(args, "second_iso", None)
    if upper is not None and (
        args.mode != "isosurface" or not math.isfinite(upper) or upper <= args.iso_value
    ):
        raise ValueError(
            "Second isovalue requires isosurface mode and a finite value above the first"
        )
    entries = sources(args.input)
    window = getattr(args, "time_window", None)
    if window is not None:
        start, end = window
        if (
            not all(math.isfinite(v) for v in window)
            or end < start
            or any(t is None for _, t in entries)
        ):
            raise ValueError("Time window requires ordered finite limits and PVD timestamps")
        entries = [(p, t) for p, t in entries if start <= t <= end]
        if not entries:
            raise ValueError("Time window contains no saved samples")
    time_step = getattr(args, "time_step", None)
    schedule = (
        playback_schedule([time for _, time in entries], time_step)
        if time_step is not None
        else None
    )
    output = Path(args.output).expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)
    # Preflight entire sequence before creating a new manifest. Never reuse stale manifests.
    manifest_path = output / "manifest.json"
    if manifest_path.exists():
        manifest_path.unlink()
    low, high = math.inf, -math.inf
    bounds = None
    warnings = []
    components = None
    volume_info = None
    field_unit = None
    gp = None
    for index, (path, _) in enumerate(entries):
        data, unit = conversion_input(path, args)
        current = center_provenance(data, args)
        if index and current != gp:
            raise ValueError("Source quadrature metadata changes across frames")
        gp = current
        if field_unit is not None and unit != field_unit:
            raise ValueError("Field unit metadata changes across frames")
        field_unit = unit
        if args.mode == "volume":
            info = volume_plan(data, args)
            if volume_info is None:
                volume_info = info
        attrs = data.GetCellData() if args.association == "CELL" else data.GetPointData()
        array = attrs.GetArray(args.field)
        if array is None:
            raise ValueError(f"{args.association} field {args.field!r} absent in {path.name}")
        if components is not None and components != array.GetNumberOfComponents():
            raise ValueError("Component count changes within the sequence")
        components = array.GetNumberOfComponents()
        expected = (
            data.GetNumberOfCells() if args.association == "CELL" else data.GetNumberOfPoints()
        )
        if array.GetNumberOfTuples() != expected:
            raise ValueError(
                f"Field tuple count does not match {args.association} geometry in {path.name}"
            )
        values = scalar_values(array, args.component)
        low, high = min(low, float(values.min())), max(high, float(values.max()))
        b = list(data.GetBounds())
        bounds = (
            b
            if bounds is None
            else [min(bounds[i], b[i]) if i % 2 == 0 else max(bounds[i], b[i]) for i in range(6)]
        )
        warnings.extend(w for w in warnings_for(data) if w not in warnings)
    if args.association == "POINT" and args.mode == "slice":
        warnings.append(
            "Point fields are interpolated by VTK at slice intersections. Cell fields are not averaged."
        )
    if args.component == "magnitude" and args.field in ("phis", "c"):
        warnings.append(
            "Magnitude explicitly selected for phase/species components; this is not a physical vector norm by default."
        )
    if args.mode == "isosurface" and args.association == "CELL":
        warnings.append(
            "Isosurface explicitly averages the selected cell scalar onto shared points before contouring; cell discontinuities are smoothed."
        )
    if args.mode == "isosurface":
        warnings.append(
            "An isovalue absent from a frame produces an empty mesh, not a fabricated surface."
        )
    if args.mode == "volume":
        warnings.append(
            "Volume caches include a mandatory validity mask; outside-domain zeros are not physical field values."
        )
        if any(path.suffix.lower() in (".vtu", ".pvtu") for path, _ in entries):
            warnings.append(
                "VTU volume is explicitly resampled at regular voxel centers; thin features below voxel resolution can disappear. CELL values stay piecewise constant; POINT scalars use shape interpolation."
            )
        warnings.append(
            "Volume uses nearest-cell scalar samples and a normalized color/opacity transfer; appearance is not a measured optical density."
        )
    scalar_range = [low, high]
    if args.range_min is not None:
        if (
            not math.isfinite(args.range_min)
            or not math.isfinite(args.range_max)
            or args.range_max <= args.range_min
        ):
            raise ValueError("Custom range must be finite and maximum greater than minimum")
        scalar_range = [args.range_min, args.range_max]
    frames = []
    for index, (path, time) in enumerate(entries):
        data, _ = conversion_input(path, args)
        name = f"frame_{index:06d}.npz"
        frame = {"index": index, "file": name, "source": str(path), "time": time}
        frame.update(element_metadata(data))
        if args.mode == "volume":
            info = volume_plan(data, args)
            values, mask = volume_arrays(data, args, info)
            info["valid_voxels"] = int(mask.sum())
            np.savez_compressed(
                output / name,
                volume=values,
                mask=mask,
                dimensions=info["dimensions"],
                origin=info["origin"],
                spacing=info["spacing"],
                bounds=info["bounds"],
            )
            frame.update(info)
        else:
            vertices, triangles, values = geometry(data, args)
            np.savez_compressed(
                output / name, vertices=vertices, triangles=triangles, values=values
            )
            frame.update(vertices=len(vertices), triangles=len(triangles))
        frames.append(frame)
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "source": str(Path(args.input).resolve()),
        "field": args.field,
        "association": args.association,
        "component": args.component,
        "mode": args.mode,
        "axis": args.axis,
        "fraction": args.fraction,
        "iso_value": getattr(args, "iso_value", 0.5),
        "surface_subdivisions": getattr(args, "surface_subdivisions", 1),
        "frames": frames,
        "frame_count": len(frames),
        "times": [t for _, t in entries],
        "bounds": bounds,
        "range": scalar_range,
        "data_range": [low, high],
        "warnings": warnings,
        "units": "source/model units (unspecified)",
        "range_basis": "all source samples across all frames, before surface/slice extraction",
    }
    if upper is not None:
        manifest["second_iso"] = upper
    if window is not None:
        manifest["time_window"] = window
    if schedule is not None:
        manifest["playback"] = schedule
    manifest["field_unit"] = field_unit
    if getattr(args, "von_mises", None):
        manifest["derived"] = {
            "quantity": "von Mises stress",
            "stress_measure": "Cauchy",
            "layout": args.von_mises,
            "evaluation": "at source tuples before extraction",
        }
    if getattr(args, "warp_field", ""):
        manifest["warp"] = {
            "field": args.warp_field,
            "association": "POINT",
            "scale": args.warp_scale,
        }
        warnings.remove("Geometry is used as stored; no displacement warp is applied.")
        warnings.append("Coordinates include the explicitly scaled point displacement.")
    if volume_info is not None:
        manifest.update(volume_info)
        manifest["bounds"] = bounds
        manifest["volume_order"] = "i-fastest (Fortran flattened nx,ny,nz)"
        manifest["transfer_normalization"] = scalar_range
    if any(any(t["geometric_order"] == 2 for t in f.get("vtk_cell_types", [])) for f in frames):
        if args.mode == "volume":
            warnings.append(
                "High-order volume probing uses VTK numerical inverse mapping with geometry-dependent tolerance; native quadratic interpolation is not an exact inverse solve. Validate accuracy for strongly distorted elements."
            )
            manifest["high_order_inverse_mapping"] = (
                "native VTK numerical inversion; tolerance is implementation/geometry dependent, not a guaranteed error bound"
            )
        if args.mode == "surface":
            warnings.append(
                "Quadratic surfaces are tessellated approximations using the selected surface subdivision level, not exact curved faces."
            )
        if args.mode in ("isosurface", "slice"):
            warnings.append(
                "VTK high-order contours/slices are polygonal approximations; surface-subdivisions does not control contour/slice accuracy."
            )
    manifest["upstream_field_processing"] = (
        "UNKNOWN unless separately documented by the exporter or user"
    )
    manifest["warnings"].append(
        "Storage association does not establish whether an upstream field was raw, averaged or SPR-recovered; this importer does not infer or repeat recovery."
    )
    provenance = getattr(args, "integration_provenance", "")
    manifest["integration_provenance"] = {
        "source": "USER_DECLARED" if provenance else "UNKNOWN",
        "label": provenance or "Not encoded or inferred from VTU cell type",
    }
    manifest["warnings"].append(
        "Element geometric order does not identify reduced/full integration or Gauss-point layout; no integration scheme is inferred."
    )
    if gp is not None:
        manifest["source_quadrature"] = gp
        manifest["upstream_field_processing"] = gp["representation"]
        if not provenance:
            manifest["integration_provenance"] = {
                "source": "VTK_FIELD_DATA",
                "label": "HEX8 center, one constitutive sample per cell",
            }
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    scan = sub.add_parser("inspect")
    scan.add_argument("input")
    build = sub.add_parser("convert")
    build.add_argument("input")
    build.add_argument("--output", required=True)
    build.add_argument("--field", required=True)
    build.add_argument("--association", choices=["CELL", "POINT"], default="CELL")
    build.add_argument("--component", default="0")
    build.add_argument(
        "--von-mises",
        choices=["row-major-9", "xx-yy-zz-xy-xz-yz"],
        help="Declare selected field to be symmetric Cauchy stress with physical shear components",
    )
    build.add_argument("--second-iso", type=float)
    build.add_argument("--time-window", type=float, nargs=2, metavar=("START", "END"))
    build.add_argument(
        "--time-step",
        type=float,
        help="PVD source-time units per Blender frame; hold previous saved state",
    )
    build.add_argument(
        "--field-unit", default="", help="Override the field unit label without rescaling"
    )
    build.add_argument("--warp-field", default="", help="VTU point displacement vector")
    build.add_argument(
        "--warp-scale",
        type=float,
        help="Signed factor in x_display = x_stored + scale * displacement",
    )
    build.add_argument(
        "--mode", choices=["surface", "slice", "isosurface", "volume"], default="surface"
    )
    build.add_argument(
        "--sample-vti-points",
        action="store_true",
        help="Sample a continuous VTI point scalar at native cell centers for volume rendering",
    )
    build.add_argument("--resample-vtu", action="store_true")
    build.add_argument(
        "--volume-resolution",
        type=int,
        nargs=3,
        default=[128, 128, 128],
        metavar=("NX", "NY", "NZ"),
    )
    build.add_argument("--max-voxels", type=int, default=16777216)
    build.add_argument("--memory-mib", type=float, default=2048.0)
    build.add_argument("--surface-subdivisions", type=int, default=1, choices=range(4))
    build.add_argument(
        "--integration-provenance",
        default="",
        help="Optional user-declared quadrature/integration label; never inferred from cell type",
    )
    build.add_argument("--iso-value", type=float, default=0.5)
    build.add_argument("--axis", choices=["X", "Y", "Z"], default="Z")
    build.add_argument("--fraction", type=float, default=0.5)
    build.add_argument("--range-min", type=float)
    build.add_argument("--range-max", type=float)
    args = parser.parse_args()
    try:
        result = inspect(args.input) if args.command == "inspect" else convert(args)
        print(json.dumps(result))
    except Exception as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
