# Testing

## Check a code change

Use a fresh scratch directory for generated fixtures. Keep worker Python separate from Blender. From the repository root, set the two executables for your platform and run:

```sh
export NW_WORKER_PYTHON="$PWD/.venv-worker/bin/python"
export BLENDER=blender
"$NW_WORKER_PYTHON" -m unittest discover -s tests -v
"$BLENDER" -b --factory-startup --python-exit-code 1 --python tests/blender_workflow_smoke.py
"$BLENDER" -b --factory-startup --python-exit-code 1 --python tests/blender_presentation_smoke.py
```

The optional native SPR test uses `NW_TIPRPO_PYTHON` when that environment is available. For layer selection and camera holds, use the standalone entry points:

```sh
scratch=$(mktemp -d)
"$NW_WORKER_PYTHON" tests/test_layers.py "$scratch"
"$BLENDER" -b --factory-startup --python-exit-code 1 --python build_layer_scene.py -- "$scratch/cache" "$scratch/scene.blend"
"$BLENDER" -b "$scratch/scene.blend" --python-exit-code 1 --python tests/blender_layers_smoke.py
```

Record the tested Blender build, worker versions and skips. A passing render is not a field-level correctness check. For converters, check coordinates, field association, discontinuities, masked samples, and refused inputs. For display changes, check the installed ZIP with a clean Blender profile and reopen the scene before accepting playback.

## Exercise the installable ZIP

In a scratch shell, set `NW_WORKER_PYTHON` and `BLENDER` as above. Use a temporary Blender profile so the smoke test never changes your normal add-ons.

```sh
scratch=$(mktemp -d)
mkdir "$scratch/profile"
python3 tools/build_addon.py "$scratch/numerixweave_viz.zip"
BLENDER_USER_RESOURCES="$scratch/profile" "$BLENDER" -b --factory-startup --python-exit-code 1 --python tests/blender_installed_smoke.py -- "$scratch/numerixweave_viz.zip"
```

This exercises the same legacy add-on installer and Blender operators as the first-view guide. It checks the installed module path, conversion of the two-cell VTI, and playback without a working converter. ZIP users can download [two-cells.vti](../assets/examples/two-cells.vti){ download="two-cells.vti" }. The smoke test reads `docs/assets/examples/two-cells.vti` from the source checkout. It does not test clicking controls on every platform or registration in an extension catalog.
