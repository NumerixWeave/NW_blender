# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Extract two independently thresholded nodal fields for a saved-time Blender scene."""

import argparse
import json
import sys
import tempfile
from pathlib import Path

import numpy as np
import vtk
from vtk.util.numpy_support import vtk_to_numpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import worker


def selected_cells(data, field):
    array = data.GetPointData().GetArray(field)
    if (
        array is None
        or array.GetNumberOfComponents() != 1
        or array.GetNumberOfTuples() != data.GetNumberOfPoints()
    ):
        raise ValueError(f"Expected one explicit POINT scalar per node for {field}")
    values = vtk_to_numpy(array).astype(np.float64)
    if not np.isfinite(values).all():
        raise ValueError(f"Nonfinite nodal values in {field}")
    selected = []
    for i in range(data.GetNumberOfCells()):
        cell = data.GetCell(i)
        if cell.GetCellDimension() != 3:
            raise ValueError("Layer selection requires volume cells")
        ids = [cell.GetPointId(j) for j in range(cell.GetNumberOfPoints())]
        if np.mean(values[ids]) > 0.75:
            selected.append(i)
    return selected


def boundary(data, ids):
    if not ids:
        return np.empty((0, 3)), np.empty((0, 3), dtype=np.int64)
    selection = vtk.vtkIdList()
    for i in ids:
        selection.InsertNextId(i)
    extract = vtk.vtkExtractCells()
    extract.SetInputData(data)
    extract.SetCellList(selection)
    surface = vtk.vtkDataSetSurfaceFilter()
    surface.SetInputConnection(extract.GetOutputPort())
    triangles = vtk.vtkTriangleFilter()
    triangles.SetInputConnection(surface.GetOutputPort())
    triangles.Update()
    result = triangles.GetOutput()
    faces = vtk_to_numpy(result.GetPolys().GetConnectivityArray()).reshape(-1, 3)
    return vtk_to_numpy(result.GetPoints().GetData()).copy(), faces.copy()


def prepare(source, config, output):
    entries = worker.sources(source)
    times = [t for _, t in entries]
    if any(t is None for t in times):
        raise ValueError("Choose a PVD with recorded physical times")
    starts = (
        worker.playback_schedule(times, config["time_per_frame"])["start_frames"]
        if "time_per_frame" in config
        else list(range(1, len(entries) + 1))
    )
    fields = [config["fields"][key] for key in ("d_s", "d_t")]
    if any(not isinstance(f, str) or not f.strip() for f in fields) or fields[0] == fields[1]:
        raise ValueError("Map d_s and d_t to distinct named nodal arrays")
    cameras = []
    for item in config.get("regions", []):
        t = item["time"]
        center = np.asarray(item["center"], dtype=float)
        extent = float(item["extent"])
        if (
            t not in times
            or center.shape != (3,)
            or not np.isfinite(center).all()
            or not np.isfinite(extent)
            or extent <= 0
        ):
            raise ValueError(
                "Each region needs an exact saved time, finite XYZ center and positive view width"
            )
        frame = starts[times.index(t)]
        if (not cameras and frame != 1) or (cameras and frame <= cameras[-1]["frame"]):
            raise ValueError(
                "Start regions at the first saved time and supply them in increasing order"
            )
        cameras.append(dict(frame=frame, time=t, center=center.tolist(), extent=extent))
    frames = []
    bounds = []
    if output.exists():
        raise ValueError("Choose a new output directory")
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        cache = Path(temp) / "cache"
        cache.mkdir()
        for idx, ((path, time), frame) in enumerate(zip(entries, starts)):
            data = worker.read(path)
            bounds.append(data.GetBounds())
            pieces = {}
            selections = []
            for layer, name in enumerate(fields):
                ids = selected_cells(data, name)
                selections.append(set(ids))
                vertices, faces = boundary(data, ids)
                pieces[f"points{layer}"] = vertices
                pieces[f"faces{layer}"] = faces
                pieces[f"cells{layer}"] = np.asarray(ids, dtype=np.int64)
            common = sorted(selections[0] & selections[1])
            pieces["overlap_points"], pieces["overlap_faces"] = boundary(data, common)
            filename = f"{idx:06d}.npz"
            np.savez_compressed(cache / filename, **pieces)
            frames.append(
                dict(
                    frame=frame,
                    time=time,
                    file=filename,
                    counts=[len(s) for s in selections],
                    overlap=len(common),
                )
            )
        if not cameras:
            boxes = np.asarray(bounds)
            low = boxes[:, ::2].min(axis=0)
            high = boxes[:, 1::2].max(axis=0)
            cameras.append(
                dict(
                    time=times[0],
                    frame=1,
                    center=((low + high) / 2).tolist(),
                    extent=float(np.linalg.norm(high - low)) * 1.6,
                )
            )
        metadata = dict(
            fields=fields,
            threshold=0.75,
            reducer="arithmetic mean of all cell nodes",
            frames=frames,
            regions=cameras,
        )
        (cache / "layers.json").write_text(json.dumps(metadata, indent=2))
        cache.rename(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source")
    parser.add_argument("config", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    prepare(args.source, json.loads(args.config.read_text()), args.output)
