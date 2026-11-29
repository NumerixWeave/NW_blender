# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Assemble a local, single-group multipart VTU series into full saved frames."""

import argparse
import math
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import vtk

sys.path.insert(0, str(Path(__file__).resolve().parent / "numerixweave_viz"))
import worker


def assemble(source, output):
    if output.exists():
        raise ValueError("Choose a new output directory")
    root = ET.parse(source).getroot()
    if root.tag != "VTKFile" or root.get("type") != "Collection":
        raise ValueError("Expected a PVD collection")
    grouped = {}
    groups = set()
    for item in root.findall("./Collection/DataSet"):
        groups.add(item.get("group", ""))
        t = float(item.get("timestep", "nan"))
        part = int(item.get("part", "-1"))
        if not math.isfinite(t) or part < 0 or len(groups) != 1:
            raise ValueError(
                "Each piece needs a finite time, a nonnegative part and a single common group"
            )
        parts = grouped.setdefault(t, {})
        if part in parts:
            raise ValueError("Duplicate part at this saved time")
        parts[part] = worker.local_entry(source.parent, item.get("file"), (".vtu",))
    if not grouped:
        raise ValueError("Expected multipart VTU entries")
    expected = set(range(len(next(iter(grouped.values())))))
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        directory = Path(tmp) / "result"
        directory.mkdir()
        root = ET.Element("VTKFile", type="Collection", version="0.1")
        series = ET.SubElement(root, "Collection")
        for idx, (time, parts) in enumerate(sorted(grouped.items())):
            if set(parts) != expected:
                raise ValueError("Require the same contiguous zero-based part IDs at every time")
            data = worker.merge_vtu_pieces([parts[i] for i in sorted(parts)])
            name = f"frame-{idx:06d}.vtu"
            writer = vtk.vtkXMLUnstructuredGridWriter()
            writer.SetFileName(str(directory / name))
            writer.SetInputData(data)
            if writer.Write() != 1 or writer.GetErrorCode():
                raise ValueError("Could not write assembled frame")
            ET.SubElement(series, "DataSet", timestep=str(time), file=name)
        ET.ElementTree(root).write(directory / "series.pvd")
        directory.rename(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    assemble(args.source, args.output)
