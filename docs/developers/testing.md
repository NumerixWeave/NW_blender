# Testing

## Check a code change

Use a fresh scratch directory for generated fixtures. Keep worker Python separate from Blender. From the repository root, set the two executables for your platform and run:

```sh
export NW_WORKER_PYTHON="$PWD/.venv-worker/bin/python"
export BLENDER=blender
"$NW_WORKER_PYTHON" -m unittest discover -s tests -v
"$BLENDER" -b --factory-startup --python-exit-code 1 --python tests/blender_workflow_smoke.py
"$BLENDER" -b --factory-startup --python-exit-code 1 --python tests/blender_presentation_smoke.py
"$BLENDER" -b --factory-startup --python-exit-code 1 --python tests/blender_render_preset_smoke.py
```

The last script starts `render_preset.py` as a separate Blender process, reads the pictures back and stops two runs. Add `-- FOLDER` to keep its pictures.

The optional native SPR test uses `NW_TIPRPO_PYTHON` when that environment is available. For layer selection and camera holds, use the standalone entry points:

```sh
scratch=$(mktemp -d)
"$NW_WORKER_PYTHON" tests/test_layers.py "$scratch"
"$BLENDER" -b --factory-startup --python-exit-code 1 --python build_layer_scene.py -- "$scratch/cache" "$scratch/scene.blend"
"$BLENDER" -b "$scratch/scene.blend" --python-exit-code 1 --python tests/blender_layers_smoke.py
```

Record the tested Blender build, worker versions and skips. A passing render is not a field-level correctness check. For converters, check coordinates, field association, discontinuities, masked samples, and refused inputs. For display changes, check the installed ZIP with a clean Blender profile and reopen the scene before accepting playback.

## Check the headless renderer

The regular suite checks the reader, settings, VTK arrays, CLI and camera without
opening a graphics context. Install FFmpeg with libx264 and ffprobe on PATH for
encoding tests. To also test the rendered images and movies, use a worker with a
working offscreen OpenGL context.

```sh
NW_TEST_OFFSCREEN=1 python -m unittest discover -s tests -v
```

These tests read back the PNGs. They check the two pixels across a jump, the
sequence-wide limits, a continuous gradient and the presence of annotations.
Volume tests probe both sides of mask boundaries, composite two layers in both
orders and check a moving tetrahedron at nonuniform saved times. For the latter,
the three snapshots must produce exactly two, three and one video frames.
The encoding test checks codec, dimensions, frame rate and frame count with ffprobe.

The session tests compare decoded pixels across changing bounds, resolutions,
annotations, empty geometry and masks. They also check cleanup on failure.
The [Linux EGL benchmark](../users/offscreen.md#benchmark-context-reuse)
checks the live renderer and compares the two paths on entire image buffers.
Keep the JSON and scientific test log together for each driver and worker build.

## Exercise the installable ZIP

In a scratch shell, set `NW_WORKER_PYTHON` and `BLENDER` as above. Use a temporary Blender profile so the smoke test never changes your normal add-ons.

```sh
scratch=$(mktemp -d)
mkdir "$scratch/profile"
python3 tools/build_addon.py "$scratch/numerixweave_viz.zip"
BLENDER_USER_RESOURCES="$scratch/profile" "$BLENDER" -b --factory-startup --python-exit-code 1 --python tests/blender_installed_smoke.py -- "$scratch/numerixweave_viz.zip"
```

This exercises the same legacy add-on installer and Blender operators as the first-view guide. It checks the installed module path, conversion of the two-cell VTI, and playback without a working converter. ZIP users can download [two-cells.vti](../assets/examples/two-cells.vti){ download="two-cells.vti" }. The smoke test reads `docs/assets/examples/two-cells.vti` from the source checkout. It does not test clicking controls on every platform or registration in an extension catalog.
