# Presets and rendering

Open **N → NumerixWeave → Presentation** in a 3D Viewport. Choosing a preset edits the setup. **Apply / preview** stages the view. **Render still** and **Render animation** write the images.

| Preset | Input | Result |
| --- | --- | --- |
| Scientific overview | Folder with scalar `manifest.json` | Camera, field caption and colorbar using the cache's range. |
| Shear / spall cutaway | Folder with `layers.json` | Translucent orange and blue selected boundaries and a white outline where both selections apply. The Y cut retains the lower half and leaves the section open. |
| Custom | Either prepared cache | Camera direction, palette, illumination, exposure, output dimensions and frame range. Layer views also expose the cut axis and retained fraction, scalar views the light and element lines of a surface. |

## Show the shape of a surface

A surface or slice is drawn in its plain field colors, so faces with the same color run together. Two settings of the custom preset help. Both are off by default, and neither works on an isosurface or a volume.

**Surface light** is a number from 0 to 1. It darkens faces by the angle between their flat normal and a direction above left of the camera. There are no lamps, shadows or highlights. The red, green and blue light of a color are reduced by the same part, so its hue stays. At 1 a face loses at most 70% of its light, which leaves more than half of its brightness on the screen for all but nearly black colors. The colorbar is not darkened and the caption says that the surface is shaded. Compare hues with the colorbar, not brightness. Do not use the light with the grayscale palette or with colors that differ only in brightness, because a shaded face then looks like another value. Cells without a number are darkened too. A white or gray part of a color scale can then look the same as a gray `missing_color`, so give `missing_color` a clear hue that the scale does not have.

**Element lines** is a width in pixels, up to 20. A mesh in the cache consists of triangles, so the cache must say which of their sides are edges of elements, in the array [`element_edges`](../developers/architecture.md#scalar-cache-v1). A cache without it is refused; `prepare_cache.py` does not write it. Each face draws the half of the line on its own side, so lines are hidden wherever the surface is, and the outline of the part is half as wide. Where elements are not much larger than the line width, the lines cover the colors.

The direction of the light and the width of the lines are worked out for the camera and picture size when a frame is loaded. After moving the camera, change the frame or use **Update display** before you render with F12. Loading or building a cache in the main panel turns both settings off until you press **Apply / preview** again.

## Map two fields

For a new two-field PVD, select a new layer-cache directory and enter the actual names of both scalar POINT fields. Set the worker executable and click **Prepare mapped layer cache**, then **Apply / preview**. The builder takes the arithmetic mean of all connectivity nodes in each 3D cell, including midside nodes. Each mapped field selects cells strictly above 0.75. A value equal to the cutoff is excluded. Cells satisfying both criteria remain in both layers. Selection counts describe the unclipped mesh.

The camera fits the series when no schedule is supplied. For a reusable zoom, give each region a saved physical time, center in model coordinates, and horizontal view width. The following example assumes saved times 2 and 2.5. With a step of 0.1, the second region starts on Blender frame 6:

```json
{
  "time_per_frame": 0.1,
  "regions": [
    {"time": 2, "center": [3, 0.5, 0.5], "extent": 10},
    {"time": 2.5, "center": [4, 0, 0], "extent": 2}
  ]
}
```

Save this as a local JSON file and select it under **Saved-time regions JSON**. Start at the first saved time and order subsequent cuts chronologically. Scrub across the cut in camera view before rendering. The editable layer scene embeds geometry for each saved state, so long series may need a shorter selection prepared upstream.

## Write PNGs

Choose an output folder. **Render still** uses the current frame and **Render animation** writes a numbered PNG sequence over the applied frame range. To render frames 5–6, use **Custom → Limit render frame range**, enter the endpoints and apply. Outputs use names such as `still-000005.png` and `frame-000006.png`. Matching files stop the operation unless you enable **Replace existing presentation PNGs**. Preview camera framing for portrait or unusually narrow outputs.

## Draw a preset from another program

`render_preset.py` in the source checkout applies a preset in background Blender. It is not part of the add-on ZIP and needs no installed add-on. Start it with a request file:

```sh
blender -b --factory-startup --python-exit-code 1 --python render_preset.py -- request.json
```

```json
{
  "schema_version": 1,
  "cache": "/data/run/two-cells-cache",
  "preset": "overview",
  "width": 960,
  "height": 720,
  "output": "/data/run/pictures",
  "first": 1,
  "last": 1
}
```

These eight keys are required. Paths are absolute. `first` and `last` are frames of the preset's timeline, counted from 1: one per saved step, or the held frames of a cache with a playback schedule. `preset` is `overview`, `layers` or `custom`; `custom` also needs `kind`, either `overview` or `layers`. At 960 × 720 the pictures are the same as those of the preset in the add-on.

The optional keys change one thing each. A key set to `null` counts as left out, and an unknown key is refused.

| Key | Meaning |
| --- | --- |
| `camera` | `position`, `target` and `up` in data coordinates, with either `parallel_scale` (half the visible height) or `view_angle` (vertical angle of a perspective camera, 1 to 170 degrees). |
| `direction` | `saved`, `top` or `front`, as in the custom preset. Not together with `camera`. |
| `cut` | For layers: `{"axis": "x", "at": 2.5, "keep": "below"}` cuts at a coordinate of the data and keeps the side `below` or `above` it. `"none"` leaves the layers whole. Without this key the preset cuts across y in the middle of the layers and keeps the lower half. An [outline](../developers/architecture.md#captions-and-an-outline-for-layers) is never cut. |
| `palette` | `standard` or `alternate`, as in the custom preset. |
| `colors` | 2 to 256 entries `[place, red, green, blue]`, all numbers from 0 to 1. Places increase from 0 to 1. Not together with `palette`. |
| `scalar_range` | Values at the two ends of the colors. Values outside take the end colors. Equal ends give every value the first color. |
| `missing_color` | Color where a surface has no number. The preset uses magenta. |
| `background` | Color behind the model. It does not change the light on an isosurface. Text turns black on a light background. Layers are then drawn without Blender's AgX view, so their colors differ from those of the preset. |
| `title` | One line of up to 100 characters in place of the first caption line. Refused for a layer cache that has captions of its own. |
| `exposure` | Stops from -8 to 8. |
| `light` | Surface light from 0 to 1, as in [the custom preset](#show-the-shape-of-a-surface). |
| `line_width`, `line_color` | Width of the element lines in pixels, from 0 to 20, and their color, by default black. |
| `legend` | `over` keeps the caption and colorbar on the picture as in the preset. `below` draws the view in the upper 79% of the height and puts them into the strip under it. |
| `video`, `fps` | `true` writes one H.264 MP4 through Blender's own FFmpeg, by default at 24 frames per second. Width and height must be even. |

`colors`, `scalar_range`, `missing_color`, `light`, `line_width`, `line_color` and `legend` apply to a scalar cache only, not to layers. Colors are display (sRGB) colors. A PNG shows the background and the cell values on a surface or slice exactly when `exposure` and `light` are 0. Isosurfaces are lit, volumes are composited from 32 colors, and POINT values blend the corner colors within each triangle, so those colors differ. H.264 is lossy.

Without `camera` the view keeps the width of the preset, so a picture wider than 4:3 cuts off its lower edge with the colorbar. With `camera` or `"legend": "below"` the caption and colorbar are refitted to the picture. With `below`, `parallel_scale` and `view_angle` describe the part of the picture above the strip. The model still shows in the strip if it extends below the view, so choose a view that holds the whole model.

The output folder gets `frame-000001.png` onward, or `animation.mp4`. Existing files are never overwritten, and each file appears under its name only when it is complete. The folder needs hard links, and Blender 5 refuses a path with braces that do not name a path variable.

Progress is one JSON object per line on standard output after the prefix `NW_RENDER `, among Blender's own lines:

```text
NW_RENDER {"event": "started", "pictures": 1}
NW_RENDER {"event": "picture", "index": 1, "frame": 1, "file": "/data/run/pictures/frame-000001.png"}
NW_RENDER {"event": "done", "pictures": 1, "output": "/data/run/pictures"}
```

Pictures of a video have no `file`; `done` names the MP4. A failure gives `{"event": "error", "message": "..."}` and a nonzero exit code. SIGTERM ends the run at once with exit code 143, keeps the finished PNGs and removes staged files. A video ends at the first frame that cannot be loaded. Windows ends a program without this signal and does not remove a file in use, so a stopped run or a failed video there can leave a `.nw-render-…` folder in the output folder.

This script has been run on Blender 5.3.0 on macOS only. It allows for the names used by Blender 4.0, but has not been run there.
