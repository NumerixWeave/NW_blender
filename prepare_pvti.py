# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Prepare a native CELL volume cache from a local, ghost-free PVTI Z-slab partition."""

import argparse
import json
import math
import sys
import tempfile
import uuid
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import numpy as np
from vtk.util.numpy_support import vtk_to_numpy

sys.path.insert(0, str(Path(__file__).resolve().parent / "numerixweave_viz"))
import worker


def extent(node, attribute):
    values = tuple(map(int, node.get(attribute, "").split()))
    if len(values) != 6 or any(values[i] >= values[i + 1] for i in (0, 2, 4)):
        raise ValueError("Expected a nondegenerate three-dimensional extent")
    return values


def partition(path):
    root = ET.parse(path).getroot()
    grid = root.find("PImageData")
    if root.tag != "VTKFile" or root.get("type") != "PImageData" or grid is None:
        raise ValueError("Expected PImageData")
    if int(grid.get("GhostLevel", 0)) != 0:
        raise ValueError("Overlapping ghost layers are unsupported")
    whole = extent(grid, "WholeExtent")
    origin = np.fromstring(grid.get("Origin", "0 0 0"), sep=" ")
    spacing = np.fromstring(grid.get("Spacing", "1 1 1"), sep=" ")
    direction = tuple(map(float, grid.get("Direction", "1 0 0 0 1 0 0 0 1").split()))
    if (
        origin.size != 3
        or spacing.size != 3
        or not np.isfinite([origin, spacing]).all()
        or min(spacing) <= 0
        or direction != tuple(np.eye(3).flat)
    ):
        raise ValueError("Expected finite axis-aligned geometry with positive spacing")
    slabs = sorted(
        (extent(n, "Extent"), worker.local_entry(path.parent, n.get("Source"), (".vti",)))
        for n in grid.findall("Piece")
    )
    z = whole[4]
    for box, _ in slabs:
        if box[:4] != whole[:4] or box[4] != z:
            raise ValueError("Require disjoint full-XY slabs with contiguous cell coverage")
        z = box[5]
    if z != whole[5]:
        raise ValueError("Slabs do not cover WholeExtent")
    return whole, origin, spacing, slabs


def prepare(args):
    path = Path(args.input).resolve()
    whole, origin, spacing, slabs = partition(path)
    dims = np.subtract(whole[1::2], whole[::2]).tolist()
    count = math.prod(dims)
    if count > args.max_voxels:
        raise ValueError("Whole volume exceeds max-voxels")
    bounds = [origin[i // 2] + spacing[i // 2] * v for i, v in enumerate(whole)]
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    frame_name = f"frame_{uuid.uuid4().hex}.npz"
    unit = components = None
    lo, hi = math.inf, -math.inf
    with tempfile.TemporaryDirectory(dir=output) as temp:
        scratch = Path(temp)
        with (scratch / "volume.npy").open("wb") as vol, (scratch / "mask.npy").open("wb") as mask:
            for stream, dtype in ((vol, np.float64), (mask, np.bool_)):
                np.lib.format.write_array_header_1_0(
                    stream, dict(descr=np.dtype(dtype).str, fortran_order=False, shape=(count,))
                )
            for box, piece in slabs:
                data, piece_unit = worker.conversion_input(piece, args)
                array = data.GetCellData().GetArray(args.field)
                shape = array.GetNumberOfComponents()
                if unit is not None and (unit != piece_unit or shape != components):
                    raise ValueError("Field unit or components differ between pieces")
                unit, components = piece_unit, shape
                worker.volume_plan(data, args)
                if (
                    tuple(data.GetExtent()) != box
                    or not np.array_equal(data.GetOrigin(), origin)
                    or not np.array_equal(data.GetSpacing(), spacing)
                    or array.GetNumberOfTuples() != data.GetNumberOfCells()
                ):
                    raise ValueError("Piece geometry or tuple count disagrees with manifest")
                for attrs in (data.GetCellData(), data.GetPointData()):
                    ghosts = attrs.GetArray("vtkGhostType")
                    if ghosts is not None and vtk_to_numpy(ghosts).any():
                        raise ValueError("Ghost cells or points are unsupported")
                values = worker.scalar_values(array, args.component)
                lo, hi = min(lo, float(values.min())), max(hi, float(values.max()))
                values.tofile(vol)
                np.ones(values.size, dtype=bool).tofile(mask)
                del data, array, attrs, ghosts, values
        fields = dict(dimensions=dims, spacing=spacing.tolist(), origin=bounds[::2], bounds=bounds)
        with zipfile.ZipFile(
            scratch / frame_name, "w", zipfile.ZIP_DEFLATED, allowZip64=True
        ) as archive:
            for key, value in fields.items():
                np.save(scratch / f"{key}.npy", value)
            for key in (*fields, "volume", "mask"):
                archive.write(scratch / f"{key}.npy", f"{key}.npy")
        frame = dict(
            index=0, file=frame_name, source=str(path), time=None, valid_voxels=count, **fields
        )
        meta = dict(
            schema_version=1,
            mode="volume",
            association="CELL",
            field=args.field,
            component=args.component,
            field_unit=unit,
            frames=[frame],
            frame_count=1,
            times=[None],
            range=[lo, hi],
            data_range=[lo, hi],
            source=str(path),
            mask_required=True,
            extent=whole,
            resampling="none; native CELL z slabs",
            conversion_memory="one VTI piece and its scalar arrays; disk-spooled output",
            **fields,
        )
        (scratch / "manifest.json").write_text(json.dumps(meta, indent=2))
        (scratch / frame_name).replace(output / frame_name)
        (scratch / "manifest.json").replace(output / "manifest.json")
    return meta


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input")
    parser.add_argument("--output", required=True)
    parser.add_argument("--field", required=True)
    parser.add_argument("--component", default="0")
    parser.add_argument("--field-unit", default="")
    parser.add_argument("--max-voxels", type=int, default=16777216)
    parser.add_argument("--memory-mib", type=float, default=2048)
    parser.set_defaults(association="CELL")
    print(json.dumps(prepare(parser.parse_args()), indent=2))
