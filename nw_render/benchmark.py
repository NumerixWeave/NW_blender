# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Compare one VTK session per PNG with reuse across the same saved snapshots."""

import hashlib
from contextlib import ExitStack
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import numpy as np
import vtk
from vtk.util.numpy_support import vtk_to_numpy


def _surface(n, phase):
    axis = np.linspace(-1, 1, n, dtype=np.float32)
    x, y = np.meshgrid(axis, axis)
    z = 0.1 * np.sin(4 * x + phase) * np.cos(3 * y)
    vertices = np.stack((x, y, z), axis=-1).reshape(-1, 3)
    lower = np.arange(n * n, dtype=np.int32).reshape(n, n)[:-1, :-1]
    offsets = np.array([[0, 1, n + 1], [0, n + 1, n]], dtype=np.int32)
    triangles = (lower.reshape(-1, 1, 1) + offsets).reshape(-1, 3)
    # A travelling wave crosses a material interface at x = 0.
    wave = np.sin(6 * x[:-1, :-1] + phase) * np.cos(4 * y[:-1, :-1])
    cells = 0.6 * wave + 0.4 * np.sign(x[:-1, :-1])
    values = np.repeat(cells, 6).reshape(-1, 3)
    return {"vertices": vertices, "triangles": triangles, "values": values}


def _volume(n, phase, bounds):
    # Cell centers in normalized coordinates. Broadcast in z,y,x order so
    # flattening yields the worker's i-fastest layout without three dense grids.
    axis = (np.arange(n, dtype=np.float32) + 0.5) * (2 / n) - 1
    z, y, x = axis[:, None, None], axis[None, :, None], axis[None, None, :]
    radius2 = x * x + y * y + z * z
    mask = (radius2 < 1) & ((x < 0) | (y < 0))
    values = np.sin(8 * radius2 - phase) * np.cos(4 * x + 3 * y - z)
    return {
        "dimensions": np.full(3, n),
        "origin": bounds[::2],
        "spacing": (bounds[1::2] - bounds[::2]) / n,
        "bounds": bounds,
        "volume": values.ravel(),
        "mask": mask.ravel(),
    }


@dataclass
class _Case:
    manifest: dict
    size: int

    def load_frame(self, index):
        phase = 2 * np.pi * self.manifest["times"][index]
        if self.manifest["mode"] == "surface":
            return _surface(self.size, phase)
        return _volume(self.size, phase, np.array(self.manifest["bounds"]))


def make_case(kind, size):
    """Generate eight deterministic snapshots on demand, without disk I/O."""
    if kind not in ("surface", "volume") or type(size) is not int or size < 2:
        raise ValueError("Expected surface or volume and an integer grid size of at least 2")
    if kind == "surface":
        bounds = [-1, 1, -1, 1, -0.11, 0.11]
        counts = {"vertices": size**2, "triangles": 2 * (size - 1) ** 2}
    else:
        bounds = [-1, 1, -0.75, 0.75, -0.5, 0.5]
        counts = {"dimensions": [size] * 3, "voxel_count": size**3, "mask_required": True}
    manifest = {
        "mode": kind,
        "field": "wave",
        "association": "CELL",
        "component": 0,
        "range": [-1, 1],
        "bounds": bounds,
        "frames": [dict(counts, index=i) for i in range(8)],
        "times": [i / 8 for i in range(8)],
    }
    return _Case(manifest, size)


def _pixels(path, spec, synthetic):
    reader = vtk.vtkPNGReader()
    reader.SetFileName(str(path))
    reader.Update()
    image = reader.GetOutput()
    if (
        reader.GetErrorCode()
        or image.GetDimensions() != (spec.width, spec.height, 1)
        or image.GetNumberOfScalarComponents() != 3
        or image.GetScalarType() != vtk.VTK_UNSIGNED_CHAR
    ):
        raise RuntimeError("Could not decode benchmark PNG as RGB at the requested resolution")
    rgb = vtk_to_numpy(image.GetPointData().GetScalars())
    if synthetic and all(channel.min() == channel.max() for channel in rgb.T):
        raise RuntimeError(f"Uniform synthetic benchmark image at snapshot {spec.frame}")
    return hashlib.sha256(rgb).digest()


def _summary(samples):
    median, p95 = np.percentile(samples, [50, 95])
    return {"median": float(median), "p95": float(p95), "total": sum(samples)}


def _now_ms():
    return perf_counter() * 1000


def _measure(cache, spec, path, frames, warmup, check_window, hashes, persistent):
    from .vtk_backend import RenderSession

    count = len(cache.manifest["frames"])
    samples = []
    window = None
    setup = teardown = 0.0
    with ExitStack() as sessions:
        for ordinal in range(1 + warmup + frames):
            cold = ordinal == 0
            step = ordinal - (1 + warmup)
            # Always restart at saved snapshot zero after the warmup.
            index = (ordinal if step < 0 else step) % count
            start = _now_ms()
            frame = cache.load_frame(index)
            loaded = _now_ms()
            ready = loaded
            if cold or not persistent:
                session = sessions.enter_context(RenderSession())
                ready = _now_ms()
                setup += ready - loaded
            settings = replace(spec, frame=index)
            session.render_png(cache.manifest, frame, settings, path)
            del frame
            written = _now_ms()
            check_window(session.window)
            if persistent:
                if cold:
                    window = session.window
                    created = window.GetContextCreationTime()
                elif session.window is not window or window.GetContextCreationTime() != created:
                    raise RuntimeError("Persistent render window or GL context changed")
            wall = written - start
            if not persistent or step == frames - 1:
                closing = _now_ms()
                sessions.close()
                elapsed = _now_ms() - closing
                teardown += elapsed
                if not persistent:
                    wall += elapsed
            if cold:
                first = wall
            elif step >= 0:
                samples.append(
                    {
                        "index": index,
                        "load_ms": loaded - start,
                        "render_ms": written - ready,
                        "wall_ms": wall,
                    }
                )
                digest = _pixels(path, settings, isinstance(cache, _Case))
                if not persistent:
                    hashes.append(digest)
                elif hashes[step] != digest:
                    raise RuntimeError(f"RGB mismatch at measured frame {step} (snapshot {index})")
            path.unlink()
    timings = {
        key: _summary([sample[key] for sample in samples])
        for key in ("load_ms", "render_ms", "wall_ms")
    }
    return {
        "cold_ms": first,
        "setup_ms": setup,
        "teardown_ms": teardown,
        **timings,
        "fps": 1000 * frames / timings["wall_ms"]["total"],
        "samples": samples,
    }


def run_benchmark(cache, spec, directory, *, frames, warmup, check_window):
    """Time one cold render, then warmup and measured frames per route.

    Wall times include loading, render/PNG output and any per-frame session
    setup and teardown. They exclude verification and the persistent session's
    final close. Session totals include the cold and warmup steps. The lazy
    OpenGL initialization is part of rendering.
    """
    if type(frames) is not int or frames < 1 or type(warmup) is not int or warmup < 0:
        raise ValueError("Expected positive frames and nonnegative warmup counts")
    hashes = []
    report = {"frames": frames, "warmup": warmup, "saved_frames": len(cache.manifest["frames"])}
    with TemporaryDirectory(dir=directory) as folder:
        path = Path(folder) / "frame.png"
        for route in ("fresh", "persistent"):
            report[route] = _measure(
                cache,
                spec,
                path,
                frames,
                warmup,
                check_window,
                hashes,
                persistent=route == "persistent",
            )
    if isinstance(cache, _Case) and frames > 1 and len(set(hashes)) == 1:
        raise RuntimeError("Synthetic snapshots all produced identical pixels")
    report["pixels_verified"] = len(hashes)
    report["speedup"] = report["persistent"]["fps"] / report["fresh"]["fps"]
    return report
