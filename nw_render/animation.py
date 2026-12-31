# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Export saved scalar snapshots to a PNG sequence or a constant-rate MP4."""

import errno
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import replace
from fractions import Fraction
from itertools import pairwise
from pathlib import Path

_MAX_FRAMES = 1_048_574  # Same ceiling as the worker's Blender playback schedule.


def _starts(manifest, timing):
    count = len(manifest["frames"])
    if timing not in ("auto", "snapshots"):
        raise ValueError("Expected timing auto or snapshots")
    if timing == "snapshots" or "playback" not in manifest:
        return range(1, count + 1)

    playback = manifest["playback"]
    if not isinstance(playback, dict) or playback.get("mode", "hold") != "hold":
        raise ValueError("Expected a hold playback schedule")
    starts = playback.get("start_frames")
    if (
        not isinstance(starts, list)
        or len(starts) != count
        or any(type(n) is not int for n in starts)
        or starts[0] != 1
        or starts[-1] > _MAX_FRAMES
        or any(b <= a for a, b in pairwise(starts))
    ):
        raise ValueError("Invalid playback.start_frames for the saved snapshots")
    if "time_per_frame" in playback:
        step = playback["time_per_frame"]
        if type(step) not in (int, float) or not 0 < step < math.inf:
            raise ValueError("Expected a positive finite playback.time_per_frame")
        # Match the worker's exact decimal rounding at saved-time boundaries.
        times = manifest["times"]
        if times[0] is None:
            raise ValueError("Physical playback requires dated snapshots")
        origin = Fraction(str(times[0]))
        interval = Fraction(str(step))
        for time, first in zip(times, starts):
            expected = 1 + math.ceil((Fraction(str(time)) - origin) / interval)
            if first != expected:
                raise ValueError("Cached playback schedule disagrees with saved times")
    return starts


def _publish_directory(source, output):
    # POSIX rename can replace a concurrently created empty directory. Use
    # the exclusive rename primitive on each supported platform instead.
    if os.name == "nt":
        source.rename(output)
        return

    import ctypes

    libc = ctypes.CDLL(None, use_errno=True)
    src, dst = os.fsencode(source), os.fsencode(output)
    if sys.platform == "linux" and hasattr(libc, "renameat2"):
        # AT_FDCWD, RENAME_NOREPLACE
        result = libc.renameat2(-100, src, -100, dst, 1)
    elif sys.platform == "darwin" and hasattr(libc, "renamex_np"):
        result = libc.renamex_np(src, dst, 4)  # RENAME_EXCL
    else:
        raise OSError("This platform cannot publish a PNG directory without overwriting")
    if result:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), output)


def _encode(ffmpeg, directory, fps, output):
    # Use fixed, relative names so even '%' in the user's path is literal.
    command = [
        ffmpeg,
        "-nostdin",
        "-v",
        "error",
        "-xerror",
        "-n",
        "-framerate",
        str(fps),
        "-start_number",
        "1",
        "-i",
        "frame_%06d.png",
        "-an",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        "movie.mp4",
    ]
    movie = directory / "movie.mp4"
    with tempfile.TemporaryFile() as errors:
        result = subprocess.run(command, cwd=directory, stderr=errors)
        if result.returncode or not movie.is_file() or not movie.stat().st_size:
            errors.seek(0)
            detail = errors.read(2048).decode(errors="replace").strip()
            raise RuntimeError(f"FFmpeg failed to encode H.264 with libx264: {detail}")
    os.link(movie, output)


def _render(session, cache, spec, directory, index, first, hold):
    source = directory / f"frame_{first:06d}.png"
    session.render_png(cache.manifest, cache.load_frame(index), replace(spec, frame=index), source)
    for number in range(first + 1, first + hold):
        target = directory / f"frame_{number:06d}.png"
        try:
            os.link(source, target)
        except OSError as exc:
            # Very long holds can reach the filesystem's per-inode link limit.
            if exc.errno != errno.EMLINK:
                raise
            shutil.copyfile(source, target)
            source = target


def animate(cache, spec, output: Path, *, fps=24, start=0, stop=None, timing="auto"):
    """Render [start, stop) saved indices, preserving whole holds in auto mode."""
    manifest = cache.manifest
    count = len(manifest["frames"])
    stop = count if stop is None else stop
    if type(start) is not int or type(stop) is not int or not 0 <= start < stop <= count:
        raise ValueError(f"Expected saved indices 0 <= start < stop <= {count}")
    if type(fps) is not int or not 1 <= fps <= 240:
        raise ValueError("Expected integer fps in [1, 240]")
    starts = _starts(manifest, timing)
    # Use the first excluded snapshot as the boundary, even on a trimmed clip.
    end = starts[stop] if stop < count else starts[-1] + 1
    frame_count = end - starts[start]
    if frame_count > _MAX_FRAMES:
        raise ValueError(f"Animation exceeds {_MAX_FRAMES} output frames")

    if (
        output.suffix.lower() not in ("", ".mp4")
        or output.name in ("", "..")
        or "\x00" in str(output)
    ):
        raise ValueError("Expected a new directory without an extension or a .mp4 output path")
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"Output already exists: {output}")
    ffmpeg = None
    if output.suffix:
        if spec.width % 2 or spec.height % 2:
            raise ValueError("MP4 requires even width and height for H.264 yuv420p")
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg is None:
            raise RuntimeError("MP4 requires FFmpeg with libx264 on PATH or use a PNG directory")

    report = {
        "mode": manifest["mode"],
        "field": manifest["field"],
        "association": manifest["association"],
        "component": manifest["component"],
        "range": list(spec.scalar_range or manifest["range"]),
        "spec": replace(spec, frame=start).to_dict(),
        "output": str(output),
        "start": start,
        "stop": stop,
        "snapshot_count": stop - start,
        "frame_count": frame_count,
        "fps": fps,
        "timing": timing,
        "duration_seconds": frame_count / fps,
    }
    from .vtk_backend import RenderSession

    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        directory = Path(temp) / "sequence"
        directory.mkdir()
        frames = []

        with RenderSession() as session:
            for index in range(start, stop):
                first = starts[index] - starts[start] + 1
                following = starts[index + 1] if index + 1 < count else end
                hold = following - starts[index]
                _render(session, cache, spec, directory, index, first, hold)
                if not ffmpeg:
                    frames.append(
                        {
                            "source_index": index,
                            "time": manifest["times"][index],
                            "first_frame": first,
                            "hold": hold,
                        }
                    )
        if ffmpeg:
            _encode(os.path.abspath(ffmpeg), directory, fps, output)
        else:
            with (directory / "timeline.json").open("w", encoding="utf-8") as file:
                json.dump(dict(report, frames=frames), file, allow_nan=False, indent=2)
            _publish_directory(directory, output)
    return report
