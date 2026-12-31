# NW Blender

Inspect a saved VTK simulation field and turn it into a Blender scene with a field caption, colorbar and saved-time playback. Use a prepared cache directly in Blender, or use the separate NumPy/VTK worker to convert VTI, VTU or PVD input. Neither NW Studio nor a NumerixWeave solver installation is required for those workflows. The optional raw integration-point recovery adapter requires a compatible tiprpo environment.

Use the [offscreen renderer](docs/users/offscreen.md) from the source checkout
for headless PNGs, saved-time PNG sequences or H.264 MP4s. The experimental VTK
backend reads the same scalar cache as the add-on and supports surfaces, slices,
isosurfaces and masked volumes. Each animation reuses one rendering context.
Only MP4 export requires FFmpeg with libx264. See the
[qualification guide](docs/users/offscreen.md#benchmark-context-reuse) for
pixel comparisons and timing on Linux EGL.

## Platform status

Only the combinations below have been run. Anything not listed is untested.

| Blender | Operating system | What was run |
| --- | --- | --- |
| 5.3.0 | macOS, Apple Silicon | Add-on ZIP installed into a clean profile and enabled. Two-cell VTI inspected, converted and staged, then the cache reopened. Multi-field workflow, presentation and render, and layer-scene reopen smoke scripts. `render_preset.py` with light, element lines, layers, pictures and video. All with 0.5.0. |
| 4.0.2 | Ubuntu 24.04, ARM64 | With 0.4.1: headless ZIP install, mesh conversion, presentation and cached playback checks. |
| 4.3.2 | Cloud environment (operating system not recorded) | Synthetic cache import, a Cycles render and a saved-scene reload, for the 0.4.1 volume fix. |

`render_preset.py`, the light and the element lines have been run only with Blender 5.3 on
macOS. Interactive use on ARM Linux, Blender 5.3 on Linux, Linux x86-64 and Windows have
not been tested. The add-on declares Blender 4.0 as its minimum version.

## Known limitations

- Raw stress recovery supports eight-point Hex8 and Hex20 inputs. Recovery from 27-point Hex20 inputs is unavailable.
- No released NumerixWeave application writes the add-on’s raw Gauss-point NPZ format. Use VTU, VTI or PVD output for the standard workflow.
- Large partitioned meshes require the [supported ownership and tiling layouts](docs/users/conversion.md). A full ordinary source frame and its working arrays must fit in memory.

## Worker Python versions

The worker needs Python 3.10 or newer, NumPy 1.24 or newer (below 3) and VTK 9.3
or newer (below 10). Both dependencies publish wheels for Python 3.10 to 3.14 on
macOS, Linux and Windows. The worker tests passed with these combinations:

| Python | NumPy | VTK |
| --- | --- | --- |
| 3.10 | 2.2.6 | 9.7.2 |
| 3.12 | 1.26.4 | 9.3.1 (lowest supported VTK) |
| 3.12 | 2.5.5 | 9.7.2 (the CI interpreter) |
| 3.14 | 2.5.5 | 9.7.2 |

The add-on itself runs inside Blender's own Python and does not need these
packages in the worker environment.

## License

The NW Blender add-on and first-party source are licensed under
[GPL-3.0-or-later](LICENSE). The installable ZIP includes the license and
[notices](NOTICE.md). It does not bundle Blender or the worker's dependencies.

## First view

1. From this directory run `python3 tools/build_addon.py numerixweave_viz.zip`.
2. In Blender's **Edit → Preferences → Add-ons**, choose **Install from Disk**, select the ZIP and enable **NumerixWeave Viz**.
3. Open the 3D Viewport sidebar (**N**) and choose **NumerixWeave**. Follow the [two-cell walkthrough](docs/users/start.md) for the external worker, or load a prepared cache directly.

## Use the worker without Blender

```sh
python3 -m venv .venv-worker
.venv-worker/bin/python -m pip install -r requirements.txt
.venv-worker/bin/python prepare_cache.py inspect docs/assets/examples/two-cells.vti
.venv-worker/bin/python prepare_cache.py docs/assets/examples/two-cells.vti --output two-cells-cache --field level --association CELL --component 0 --mode surface
.venv-worker/bin/python -m unittest discover -s tests -v
```

On Windows use `.venv-worker/Scripts/python.exe`. Use a fresh cache directory. In the supplied fixture the two adjacent unit cubes have discontinuous cell values 0 and 1; the surface should preserve that distinction, not interpolate it away. A rendered picture is a visualization derivative, not validation of a physical field.

[User and developer guides](docs/index.md) · [Render gallery](docs/gallery.md) · [Scientific scope and limitations](docs/developers/architecture.md) · [Worker conversion details](docs/users/conversion.md) · [Build the docs](docs/developers/docs.md)

[Contributing and reporting issues](CONTRIBUTING.md)

The worker reads VTU, VTI and PVD files such as those written by the [NumerixWeave](https://github.com/NumerixWeave/NumerixWeave) post-processing tools (`tiprpo`); `tests/test_tiprpo_interop.py` converts small files written by the tiprpo 0.6.0 writers. The source of this add-on is at <https://github.com/NumerixWeave/NW_blender>.
