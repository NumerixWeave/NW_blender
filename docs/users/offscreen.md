# Render a scientific cache without Blender

Use the external worker environment from the [first-view guide](start.md) in the source
checkout. This experimental tool writes still PNGs, numbered PNG sequences and
H.264 MP4s. It is separate from the installable add-on ZIP and needs no solver.

On Linux use a VTK build with EGL and a working OpenGL driver, such as Mesa for CPU
rendering. A VTK 9.3 X-only worker can still prepare and validate caches. For headless
rendering use a recent wheel in the worker environment.

```sh
python -m pip install -r requirements.txt "vtk>=9.4,<10"
python prepare_cache.py docs/assets/examples/two-cells.vti --output two-cells-cache \
  --field level --association CELL --component 0 --mode surface
python -m nw_render validate two-cells-cache --all-frames
python -m nw_render render two-cells-cache --output renders/level.png
```

Look for two adjacent unit cubes with a sharp jump from blue to yellow. The caption
identifies the field and association. The colorbar uses the cache range across all
saved frames.

## Render a masked volume

The converter stores a scalar and a validity flag for every voxel. The renderer
uses a separate binary mask. An outside-domain zero contributes nothing, while
a valid zero uses the chosen color and opacity. An entirely masked frame still
gets its place on the timeline.

Try this example with the two saved Hex8 states in the checkout. The VTU
converter requires explicit resampling. Choose a grid fine enough to resolve the
smallest feature of interest.

```sh
python prepare_cache.py tests/data/tiprpo_0_6_0/series.pvd --output bar-cache \
  --field level --association CELL --mode volume --resample-vtu \
  --volume-resolution 48 24 24 --time-step 0.1
python -m nw_render validate bar-cache --all-frames
python -m nw_render render bar-cache --frame 1 --output renders/bar.png
```

For VTI CELL input, use `--mode volume` without resampling. See the
[conversion guide](conversion.md) for POINT fields and partitioned datasets.

The ray caster uses nearest voxel samples, full cell bounds and unlit compositing.
The colorbar describes individual sample colors. Each pixel can contain several
samples and background. Use the cached values and mask for quantitative work.
Changing `volume_opacity` changes the visibility of the interior. For example,
save the following settings as `volume.json` for the bar example.

```json
{
  "width": 960,
  "height": 540,
  "volume_opacity": [0.03, 0.25],
  "volume_unit_distance": 0.05
}
```

Each endpoint gives opacity over one reference distance in model units. The
renderer interpolates opacity linearly between scalar limits. With an opacity
of 0.5, two such distances of uniform material accumulate to roughly 0.75.
Use the same explicit reference distance to compare caches at different grid
resolutions. The default uses the smallest first-grid spacing for the sequence.

## Animate saved frames

```sh
python -m nw_render animate bar-cache --spec volume.json --fps 12 --output renders/bar-frames
python -m nw_render animate bar-cache --spec volume.json --fps 12 --output renders/bar.mp4
```

- A new directory name without an extension produces `frame_000001.png` onward
  and `timeline.json`. Each timeline entry lists the zero-based source index,
  source time, one-based first output frame and number of frames held. Repeated
  PNGs can share a hard link. Copy one before editing it in place.
- A new `.mp4` file requires FFmpeg with libx264 on PATH and even dimensions.
  H.264 with 4:2:0 chroma subsampling is lossy. Use the PNGs for pixel comparisons.
- The default `--timing auto` honors the schedule written by `--time-step`.
  For the example, saved times 0 and 0.5 give five frames of the first state and
  one of the second. With no schedule, each snapshot appears once.
  `--timing snapshots` always displays each snapshot once. No intermediate
  simulation states are interpolated.
- `--fps` controls viewing speed (integer 1–240, default 24). It does not set the
  physical time step. `--start` includes the first saved index and `--stop`
  excludes the end index. Trimming preserves each selected hold. Animation
  defaults to the entire cache and ignores the still-image `frame` setting.
- Framing and scalar limits stay fixed across the sequence. The command loads
  one saved frame at a time and stages the PNGs beside the requested output.
  Allow disk space for the sequence even for MP4. Existing destinations are
  refused. Up to 1,048,574 output frames are supported.

## Repeat a view

Save this example as `view.json` to look down the positive Z axis, with a white
background and a fixed scalar range.

```json
{
  "schema_version": 1,
  "width": 1200,
  "height": 600,
  "view": "+z",
  "background": [1, 1, 1],
  "palette": "nw",
  "scalar_range": [0, 1],
  "caption": true,
  "legend": true
}
```

```sh
python -m nw_render render two-cells-cache --spec view.json --frame 0 --output renders/top.png
```

The command prints JSON with the effective settings, range, field, saved index and
time. `--frame` overrides the index in the spec. Saved indices start at zero and
refer to source snapshots, independent of timeline holds. Choose a new output
filename on each run. Publication uses a hard link in the output directory to avoid
overwrites, so the destination filesystem must support hard links.

## RenderSpec v1

| Key | Meaning and default |
| --- | --- |
| `schema_version` | Integer `1`. Missing keys use the v1 defaults. Unknown keys are rejected. |
| `frame` | Saved index, default `0`. |
| `width`, `height` | 1280 × 720 by default. Each dimension must be 1–8192 pixels, with at most 33,554,432 pixels in total. Annotations require at least 32 pixels on each axis. |
| `view` | `iso` by default or one of `+x`, `-x`, `+y`, `-y`, `+z`, `-z`. The sign gives the camera side. Z views use +Y up. Other views use +Z up. Each preset fits the full sequence bounds. |
| `camera` | Optional explicit orthographic camera in source coordinates. Omit `view` when supplying it. |
| `background` | Three RGB components in [0, 1]. Default `[0.08, 0.09, 0.11]`. |
| `palette` | `nw` (blue through cyan to yellow) or `gray`. |
| `scalar_range` | Optional finite ordered pair overriding the cache limits. Values outside the interval are clipped. Equal endpoints map to the first color. |
| `volume_opacity` | Opacity at the low and high limits, default `[0.05, 0.35]`. Each endpoint must be in [0, 1]. Decreasing ramps are allowed. |
| `volume_unit_distance` | Positive model length for the opacity ramp. Defaults to the smallest first-grid spacing. |
| `caption`, `legend` | Independent booleans, both true by default. |

An explicit camera replaces automatic fitting. Set the visible half-height with
`parallel_scale` and leave room for annotations or switch them off.

```json
{
  "camera": {
    "position": [1, 0.5, 6],
    "target": [1, 0.5, 0.5],
    "up": [0, 1, 0],
    "parallel_scale": 0.85
  }
}
```

## Scientific interpretation

- Surfaces and slices keep CELL samples flat. POINT colors are mapped per triangle
  corner and interpolated as RGB. This can differ from interpolating a scalar first
  and then applying a nonlinear colormap. Use source arrays for quantitative work.
- For a CELL isosurface, the converter averages onto points before contouring. Empty
  contours are valid and can show only the background and annotations.
- The renderer uses unlit RGB colors. Blender color management and presentation
  settings can produce different pixels. RenderSpec v1 currently drives the VTK
  command only. The Blender add-on continues to read the same cache as before.
- Validation checks cache structure and numeric consistency, including volume masks.
  It does not establish accuracy of the simulation, contour position or recovery.

## Deployment

The Linux path selects EGL directly and does not need an X server. For an explicitly
configured OSMesa installation, set `VTK_DEFAULT_OPENGL_WINDOW=vtkOSOpenGLRenderWindow`.
Test the selected VTK build and driver together before batch use. The initial
tests used Linux x86-64, VTK 9.6.2 and Mesa EGL with software rendering. Volume
ray casting requires OpenGL 3D textures large enough for the grid. Discrete
GPUs, other systems and OSMesa remain untested.

## Benchmark context reuse

Animation opens one VTK window and keeps its OpenGL context until the sequence
finishes or fails. The renderer, camera, overlays, mappers and data are rebuilt
for each saved snapshot so a new frame can change topology or mask. The
single-image command still owns a dedicated window. A Python caller can also
use `with RenderSession() as session` from `nw_render.vtk_backend` and call
`session.render_png(cache.manifest, cache.load_frame(i), spec, path)` with
`spec.frame` set to `i`. Use a fresh scratch path for each PNG. Keep the
session on one thread and leave publication of the result to the caller.

From a Linux source checkout with EGL-enabled VTK, run a software baseline on
Mesa using a new output directory.

```sh
python tools/qualify_gpu.py --target software --output mesa-run
```

For NVIDIA qualification, select `--target spark` on an ARM64 GB10 host or
`--target athena` inside a single-GPU Slurm step. The process must see one CUDA
device. It matches the CUDA UUID to an EGL device or uses a unique NVIDIA
CUDA handle when the EGL UUID is unavailable. The tool checks the live display
and both graphics vendors at preflight and after every benchmark render.
Ambiguous devices, software fallback, failed scientific tests, a recreated
persistent context or unequal decoded RGB frames fail the run.

Read `report.json` and `scientific-tests.log` together. Only a successful exit
with `GPU_QUALIFIED` qualifies a GPU. `SOFTWARE_BASELINE` is a separate result.
A report left at `RUNNING` indicates incomplete work. The tests cover mask
boundaries, valid zero, opacity, cell jumps, gradients, contours and motion.

- The default workloads are a moving 1,002,528-triangle surface and a masked
  128³ volume at 960 × 540. Change points per side with `--surface-size`, cells
  per side with `--volume-size`, and resolution with `--width` and `--height`.
- Add `--cache DIRECTORY` to time a saved sequence too. An optional `--spec FILE`
  controls that case's view and resolution. Both routes start measurement at
  snapshot zero and cycle through saved indices, ignoring holds and `spec.frame`.
- Each route renders a separate first frame, then `--warmup` frames (default 1)
  and `--frames` measured frames (default 8). The fresh path runs first.
  File and shader caches can affect repeat runs. Compare repeated runs using
  identical settings and storage.
- Wall time covers load or generation, rendering, readback, PNG writing and
  per-frame session overhead. Verification and final persistent teardown are
  outside steady-state timing. Lazy GL initialization falls under render time.
  Setup and teardown totals include first and warmup frames. The JSON contains
  individual samples, median, p95, throughput and the ratio of persistent to
  fresh throughput. A ratio above one favors reuse. Peak RSS measures host
  memory for the worker process. Movie encoding is outside the benchmark.
