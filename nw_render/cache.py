# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Read a scalar worker cache without importing VTK or Blender."""

import json
import math
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from zipfile import BadZipFile
from zlib import error as ZlibError

import numpy as np


def _finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def _count(metadata, key, expected):
    value = metadata.get(key, expected)
    if type(value) is not int or value != expected:
        raise ValueError(f"Invalid {key}, expected {expected}")


def _frame_path(directory, frame):
    name = frame.get("file")
    if not isinstance(name, str) or ":" in name or "\\" in name:
        raise ValueError("Expected a relative NPZ frame file")
    relative = Path(name)
    if relative.is_absolute() or ".." in relative.parts or relative.suffix.lower() != ".npz":
        raise ValueError(f"Expected a relative NPZ frame file, got {name!r}")
    path = (directory / relative).resolve()
    if not path.is_relative_to(directory) or not path.is_file():
        raise ValueError(f"Missing frame or path outside cache directory: {name!r}")
    return path


def _validate_manifest(directory, manifest):
    if not isinstance(manifest, dict) or "schema_version" not in manifest:
        raise ValueError("Expected a versioned scalar cache manifest")
    _count(manifest, "schema_version", 1)
    if manifest.get("mode") not in ("surface", "slice", "isosurface", "volume"):
        raise ValueError("Unsupported scalar cache mode")
    if manifest.get("association") not in ("CELL", "POINT"):
        raise ValueError("Expected CELL or POINT field association")
    if not isinstance(manifest.get("field"), str) or not manifest["field"].strip():
        raise ValueError("Missing field name")
    component = manifest.get("component")
    if component not in ("magnitude", "dominant") and not str(component).isdecimal():
        raise ValueError("Invalid field component")
    for key, size in (("range", 2), ("data_range", 2), ("bounds", 6)):
        if key == "data_range" and key not in manifest:
            continue
        values = manifest.get(key)
        if (
            not isinstance(values, list)
            or len(values) != size
            or not all(map(_finite, values))
            or any(a > b for a, b in zip(values[::2], values[1::2]))
        ):
            raise ValueError(f"Expected {size} finite, ordered numbers for {key}")

    frames, times = manifest.get("frames"), manifest.get("times")
    if not isinstance(frames, list) or not frames:
        raise ValueError("Cache must contain at least one saved frame")
    _count(manifest, "frame_count", len(frames))
    if not isinstance(times, list) or len(times) != len(frames):
        raise ValueError("Expected one time per saved frame")
    if times != [None] and (
        not all(map(_finite, times)) or any(a >= b for a, b in pairwise(times))
    ):
        raise ValueError("Saved times must be finite and strictly increasing")
    for index, frame in enumerate(frames):
        if not isinstance(frame, dict):
            raise ValueError(f"Invalid frame entry at index {index}")
        _count(frame, "index", index)
        if frame.get("source_association", manifest["association"]) != manifest["association"]:
            raise ValueError(f"Conflicting source association at frame {index}")
        time = frame.get("time", times[index])
        if isinstance(time, bool) or time != times[index]:
            raise ValueError(f"Conflicting time at frame {index}")
        _frame_path(directory, frame)


def _mesh(data, manifest, frame):
    vertices, faces, values = data["vertices"], data["triangles"], data["values"]
    if vertices.ndim != 2 or vertices.shape[1] != 3:
        raise ValueError("Expected vertices with shape (n, 3)")
    if faces.ndim != 2 or faces.shape[1] != 3 or faces.dtype.kind not in "iu":
        raise ValueError("Expected integer triangles with shape (n, 3)")
    if faces.size and (faces.min() < 0 or faces.max() >= len(vertices)):
        raise ValueError("Triangle index outside vertex array")
    if values.shape != faces.shape:
        raise ValueError("Expected one scalar per triangle corner with shape (n, 3)")
    edges = data.get("element_edges")
    if edges is not None and (edges.dtype != bool or edges.shape != faces.shape):
        raise ValueError("Expected one boolean per triangle side in element_edges, shape (n, 3)")
    _count(frame, "vertices", len(vertices))
    _count(frame, "triangles", len(faces))
    # Contouring can legitimately produce no geometry. It also averages CELL
    # samples onto points before extraction, unlike a surface or slice.
    if manifest["mode"] != "isosurface":
        if not faces.size:
            raise ValueError("Empty surface or slice")
        if manifest["association"] == "CELL" and not (values == values[:, :1]).all():
            raise ValueError("CELL samples must be constant across each triangle")


def _volume(data, manifest, frame):
    dims, bounds = data["dimensions"], data["bounds"]
    origin, spacing = data["origin"], data["spacing"]
    if dims.shape != (3,) or dims.dtype.kind not in "iu" or (dims <= 0).any():
        raise ValueError("Expected three positive integer volume dimensions")
    if spacing.shape != (3,) or origin.shape != (3,) or (spacing <= 0).any():
        raise ValueError("Expected a 3D volume origin and positive spacing")
    if bounds.shape != (6,) or (bounds[1::2] <= bounds[::2]).any():
        raise ValueError("Expected nondegenerate 3D volume bounds")
    if not np.allclose(bounds[::2], origin) or not np.allclose(
        bounds[1::2], origin + dims.astype(float) * spacing
    ):
        raise ValueError("Volume bounds disagree with origin, spacing or dimensions")
    # The manifest has sequence bounds and the first grid's dimensions. The
    # grid itself may change, so use each frame's own metadata for comparison.
    for key in ("dimensions", "bounds", "origin", "spacing"):
        if key in frame and not np.array_equal(frame[key], data[key]):
            raise ValueError(f"Volume {key} differs from frame metadata")
    count = math.prod(map(int, dims))
    _count(frame, "voxel_count", count)
    if data["volume"].shape != (count,):
        raise ValueError("Expected a flat i-fastest volume matching the grid size")
    mask = data.get("mask")
    if mask is None:
        if manifest.get("mask_required") or frame.get("mask_required"):
            raise ValueError("Missing required volume mask")
        valid = count
    else:
        if mask.shape != (count,) or not ((mask == 0) | (mask == 1)).all():
            raise ValueError("Volume mask must contain one zero or one per voxel")
        valid = int(np.count_nonzero(mask))
    _count(frame, "valid_voxels", valid)


def _read_npz(path):
    with np.load(path, allow_pickle=False) as archive:
        data = {}
        for key in archive.files:
            array = archive[key]
            kinds = {"mask": "biuf", "element_edges": "b"}.get(key, "iuf")
            if key in data or not isinstance(array, np.ndarray) or array.dtype.kind not in kinds:
                raise ValueError(f"Invalid or duplicate array {key!r}")
            if array.dtype.kind == "f" and not np.isfinite(array).all():
                raise ValueError(f"Non-finite samples in {key}")
            data[key] = array.astype(array.dtype.newbyteorder("="), copy=False)
    return data


@dataclass(frozen=True, slots=True)
class Cache:
    directory: Path
    manifest: dict

    def load_frame(self, index: int) -> dict[str, np.ndarray]:
        """Read one zero-based saved snapshot, independent of timeline holds."""
        frames = self.manifest["frames"]
        if type(index) is not int or not 0 <= index < len(frames):
            raise ValueError(f"Invalid saved frame index {index!r}")
        frame = frames[index]
        try:
            path = _frame_path(self.directory, frame)
            data = _read_npz(path)
            validate = _volume if self.manifest["mode"] == "volume" else _mesh
            validate(data, self.manifest, frame)
            return data
        except (
            OSError,
            ValueError,
            TypeError,
            KeyError,
            EOFError,
            OverflowError,
            RuntimeError,
            BadZipFile,
            ZlibError,
        ) as exc:
            raise ValueError(f"Invalid cache frame {index}: {exc}") from exc


def load_cache(path: str | Path) -> Cache:
    """Validate the scalar manifest and its local references. Load NPZs on demand."""
    try:
        path = Path(path).expanduser()
        if path.is_dir():
            path = path / "manifest.json"
        directory = path.parent.resolve()
        if path.resolve().parent != directory or not path.is_file():
            raise ValueError(f"Missing or nonlocal manifest: {path}")
        manifest = json.loads(path.read_text(encoding="utf-8"))
        _validate_manifest(directory, manifest)
        return Cache(directory, manifest)
    except (OSError, TypeError, OverflowError, RuntimeError) as exc:
        raise ValueError(f"Invalid cache manifest: {exc}") from exc
