# Presets and rendering

Open **N → NumerixWeave → Presentation** in a 3D Viewport. Choosing a preset edits the setup. **Apply / preview** stages the view. **Render still** and **Render animation** write the images.

| Preset | Input | Result |
| --- | --- | --- |
| Scientific overview | Folder with scalar `manifest.json` | Camera, field caption and colorbar using the cache's range. |
| Shear / spall cutaway | Folder with `layers.json` | Translucent orange and blue selected boundaries and a white outline where both selections apply. The Y cut retains the lower half and leaves the section open. |
| Custom | Either prepared cache | Camera direction, palette, illumination, exposure, output dimensions and frame range. Layer views also expose the cut axis and retained fraction. |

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
