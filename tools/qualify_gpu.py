# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Qualify the scientific renderer and compare fresh and reused EGL contexts."""

import argparse
import json
import os
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def scientific_tests(directory):
    tests = [
        "test_vtk_volume",
        "test_volume_series",
        "test_render_session",
        "test_render_cli.RenderCLI.test_volume_png_thin_vti_preserves_valid_zero",
        "test_render_cli.RenderCLI.test_png_preserves_cell_jump_and_series_range",
        "test_render_cli.RenderCLI.test_png_point_slice",
        "test_render_cli.RenderCLI.test_annotated_isosurface",
    ]
    env = dict(os.environ, NW_TEST_OFFSCREEN="1")
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT / "tests"), env.get("PYTHONPATH", "")])
    path = directory / "scientific-tests.log"
    with path.open("w") as log:
        result = subprocess.run(
            [sys.executable, "-m", "unittest", "-v", *tests],
            cwd=ROOT,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    if result.returncode or "skipped=" in path.read_text(errors="replace"):
        raise RuntimeError(f"Required offscreen tests failed or skipped. See {path}")


def revision():
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, stderr=subprocess.DEVNULL, text=True
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def save(directory, report):
    path = directory / "report.tmp"
    path.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    path.replace(directory / "report.json")


def qualify(args, report):
    from nw_render.gpu import bind_gpu, describe_window, verify_window

    os.environ["VTK_DEFAULT_OPENGL_WINDOW"] = "vtkEGLRenderWindow"
    if args.target == "software":
        os.environ["LIBGL_ALWAYS_SOFTWARE"] = "1"
        os.environ.pop("NW_EGL_DEVICE_INDEX", None)
        binding = None
    else:
        binding = bind_gpu(args.target, report)

    import resource

    import numpy as np
    import vtk

    from nw_render import RenderSpec, load_cache
    from nw_render.benchmark import make_case, run_benchmark
    from nw_render.vtk_backend import RenderSession

    report.update(numpy=np.__version__, vtk=vtk.vtkVersion.GetVTKVersion(), window_checks=0)
    spec = RenderSpec(width=args.width, height=args.height, caption=False, legend=False)

    def check_window(window):
        info = describe_window(window)
        if report.setdefault("graphics", info) != info:
            raise RuntimeError(f"Renderer changed during the run to {info}")
        verify_window(info, binding)
        report["window_checks"] += 1

    probe = make_case("surface", 16)
    with TemporaryDirectory(dir=args.output) as tmp, RenderSession() as session:
        session.render_png(probe.manifest, probe.load_frame(0), spec, Path(tmp) / "probe.png")
        check_window(session.window)
    report["phase"] = "scientific_tests"
    save(args.output, report)
    scientific_tests(args.output)
    report["scientific_tests"] = "passed"
    cases = [
        ("surface", make_case("surface", args.surface_size), spec),
        ("volume", make_case("volume", args.volume_size), spec),
    ]
    if args.cache:
        real = load_cache(args.cache)
        view = (
            RenderSpec.from_dict(json.loads(args.spec.read_text(encoding="utf-8")))
            if args.spec
            else spec
        )
        cases.append(("cache", real, view))
    report["cases"] = {}
    for name, cache, view in cases:
        report["phase"] = name
        save(args.output, report)
        metrics = run_benchmark(
            cache,
            view,
            args.output,
            frames=args.frames,
            warmup=args.warmup,
            check_window=check_window,
        )
        manifest = cache.manifest
        metrics.update(
            spec=view.to_dict(),
            mode=manifest["mode"],
            field=manifest["field"],
            association=manifest["association"],
            first_snapshot=manifest["frames"][0],
        )
        report["cases"][name] = metrics
        report["peak_worker_rss_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        print(
            f"{name}  fresh {metrics['fresh']['fps']:.2f} fps  persistent "
            f"{metrics['persistent']['fps']:.2f} fps  ratio {metrics['speedup']:.2f}x",
            flush=True,
        )
    report["phase"] = "complete"
    report["status"] = "SOFTWARE_BASELINE" if binding is None else "GPU_QUALIFIED"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--target", required=True, choices=["spark", "athena", "software"])
    parser.add_argument("--output", type=Path, required=True, help="New results directory")
    parser.add_argument("--cache", type=Path, help="Also benchmark this scientific cache")
    parser.add_argument("--spec", type=Path, help="Optional view for the additional cache")
    parser.add_argument("--frames", type=int, default=8)
    parser.add_argument("--warmup", type=int, default=1)
    parser.add_argument("--surface-size", type=int, default=709, help="Points per side")
    parser.add_argument("--volume-size", type=int, default=128, help="Cells per side")
    parser.add_argument("--width", type=int, default=960)
    parser.add_argument("--height", type=int, default=540)
    args = parser.parse_args(argv)
    if args.spec and not args.cache:
        parser.error("--spec requires --cache")
    if args.frames < 2 or args.warmup < 0:
        parser.error("Use at least two measured frames and nonnegative warmup")
    if not (16 <= args.surface_size <= 2049 and 16 <= args.volume_size <= 512):
        parser.error("Surface size must be 16–2049 and volume size 16–512")
    if min(args.width, args.height) < 64:
        parser.error("Use at least 64 pixels per side")
    try:
        args.output.mkdir(parents=True, exist_ok=False)
    except OSError as exc:
        parser.error(str(exc))
    report = dict(
        status="RUNNING",
        phase="preflight",
        started=datetime.now(timezone.utc).isoformat(),
        target=args.target,
        platform=platform.platform(),
        machine=platform.machine(),
        python=platform.python_version(),
        commit=revision(),
        parameters={k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()},
        environment={
            k: os.environ[k]
            for k in ("CUDA_VISIBLE_DEVICES", "SLURM_JOB_ID", "SLURM_STEP_GPUS")
            if k in os.environ
        },
    )
    save(args.output, report)
    try:
        qualify(args, report)
    except Exception as exc:
        report.update(status="FAILED", error=f"{type(exc).__name__}: {exc}")
        print(report["error"], file=sys.stderr)
    save(args.output, report)
    print(report["status"], args.output / "report.json")
    return int(report["status"] == "FAILED")


if __name__ == "__main__":
    sys.exit(main())
