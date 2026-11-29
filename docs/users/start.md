# Install and open a first view

Use the add-on ZIP built from the source below. In Blender 5.3, open **Edit → Preferences → Add-ons**, choose **Install from Disk** in the menu, select the ZIP and enable **NumerixWeave Viz**. In the 3D Viewport press **N** and select **NumerixWeave**.

If you have the source checkout, create the installable ZIP from its root:

```sh
python3 tools/build_addon.py numerixweave_viz.zip
```

## With a prepared cache

In **Presentation**, select the folder containing `manifest.json` as **Presentation cache**, choose **Scientific overview**, and click **Apply / preview**. The camera, caption and colorbar use the cached field and range. A folder containing `layers.json` uses **Shear / spall cutaway** instead. Prepared-cache playback works with Blender's bundled Python. Keep scalar caches beside the saved project when moving it.

## With a VTI file

1. Download [two-cells.vti](../assets/examples/two-cells.vti){ download="two-cells.vti" }. This synthetic grid contains two adjacent unit cubes with cell values 0 and 1.
2. From a source checkout, set up a separate worker environment. On macOS or Linux:

    ```sh
    python3 -m venv .venv-worker
    .venv-worker/bin/python -m pip install -r requirements.txt
    ```

    On Windows, use the environment's `Scripts/python.exe`. Use a Python version with NumPy and VTK wheels for your platform.

3. Start an empty scene. In **NumerixWeave Viz**, set **Worker Python** to that environment's executable. Choose the downloaded VTI and click **Inspect source**. Select `level`, **CELL**, component `0` and **Outer surface**.
4. Set **Cache folder** to a fresh writable directory. Click **Build / refresh preview**, then **Frame camera + caption**. The two cells should show opposite ends of the color ramp. A single file has no saved collection time.
5. To reproduce the same cache outside Blender, run the command below from the checkout root, substituting the path to your downloaded file. Select the output folder in Blender as a prepared scalar cache.

    ```sh
    .venv-worker/bin/python prepare_cache.py two-cells.vti --output two-cells-cache --field level --association CELL --component 0 --mode surface
    ```

If inspection fails, run `python -c "import vtk, numpy"` with the exact worker executable. If a cache fails to load after moving a scene, reselect its folder and check that every frame listed in its manifest was copied.
