# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Validate a scientific cache, render a PNG or animate saved frames."""

import argparse
import json
import os
import tempfile
from dataclasses import replace
from pathlib import Path

from . import RenderSpec, load_cache


def _render(cache, spec, output):
    if output.suffix.lower() != ".png":
        raise ValueError("Expected a .png output path")
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"Output already exists: {output}")
    frame = cache.load_frame(spec.frame)
    from .vtk_backend import render_png

    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        scratch = Path(folder) / "frame.png"
        render_png(cache.manifest, frame, spec, scratch)
        # Publish a complete file, refusing even a concurrent writer's output.
        os.link(scratch, output)


def run(args):
    cache = load_cache(args.cache)
    manifest = cache.manifest
    spec = RenderSpec()
    if args.spec:
        spec = RenderSpec.from_dict(json.loads(args.spec.read_text(encoding="utf-8")))
    if args.command == "animate":
        from .animation import animate

        return animate(
            cache,
            spec,
            args.output,
            fps=args.fps,
            start=args.start,
            stop=args.stop,
            timing=args.timing,
        )
    if args.frame is not None:
        spec = replace(spec, frame=args.frame)
    count = len(manifest["frames"])
    if spec.frame >= count:
        raise ValueError(f"Frame {spec.frame} outside saved indices 0 through {count - 1}")
    report = {
        "mode": manifest["mode"],
        "field": manifest["field"],
        "association": manifest["association"],
        "component": manifest["component"],
        "frame_count": count,
        "range": spec.scalar_range or manifest["range"],
        "spec": spec.to_dict(),
        "time": manifest["times"][spec.frame],
    }
    if args.command == "validate":
        indices = range(count) if args.all_frames else (spec.frame,)
        for index in indices:
            cache.load_frame(index)
        report["validated_frames"] = len(indices)
    else:
        _render(cache, spec, args.output)
        report["output"] = str(args.output)
    return report


def main():
    parser = argparse.ArgumentParser(prog="python -m nw_render", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    validate = commands.add_parser("validate", help="check arrays and settings without VTK")
    render = commands.add_parser("render", help="render one saved frame with VTK offscreen")
    animate = commands.add_parser("animate", help="write a PNG sequence or MP4 from saved frames")
    for command in (validate, render, animate):
        command.add_argument("cache", type=Path, help="cache directory or manifest.json")
        command.add_argument("--spec", type=Path, help="RenderSpec v1 JSON file")
        if command is animate:
            continue
        selection = command.add_mutually_exclusive_group()
        selection.add_argument("--frame", type=int, help="override the zero-based saved frame")
        if command is validate:
            selection.add_argument("--all-frames", action="store_true", help="check all NPZs")
    render.add_argument("--output", type=Path, required=True, help="new PNG path")
    animate.add_argument("--output", type=Path, required=True, help="new directory or .mp4 file")
    animate.add_argument("--fps", type=int, default=24, help="playback frames per second (1-240)")
    animate.add_argument("--start", type=int, default=0, help="first saved index, inclusive")
    animate.add_argument("--stop", type=int, help="end saved index, exclusive")
    animate.add_argument(
        "--timing",
        choices=("auto", "snapshots"),
        default="auto",
        help="honor cached holds (default) or display each snapshot once",
    )
    try:
        print(json.dumps(run(parser.parse_args()), allow_nan=False))
    except (ImportError, OSError, ValueError, RuntimeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
