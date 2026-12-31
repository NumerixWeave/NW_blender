# Architecture and support

The add-on is a client of the saved output. Solver installation is optional for its normal import, conversion and playback paths. The workflows documented here have been checked on Blender 5.3.0 build `02f0899d78e3` on macOS.

| Stage | Code in the checkout | Data boundary |
| --- | --- | --- |
| Inspect and convert | `prepare_cache.py` dispatches to `numerixweave_viz/worker.py` in an external Python process | VTK and NumPy read source files. Preflight checks field association, per-frame consistency, finite values, geometry and range. |
| Cache | Scalar `manifest.json` plus numbered NPZ frames | Manifest records association, range, provenance and saved times. Mesh frames contain vertices, triangles and scalar samples. Volume frames contain a scalar grid and validity mask. |
| Renderer-independent reader | `nw_render/cache.py` and `nw_render/spec.py` | NumPy and the standard library load one saved frame at a time and validate presentation settings. |
| Offscreen PNG | `nw_render/vtk_backend.py` and `vtk_volume.py` | VTK consumes one mesh or volume frame and RenderSpec v1. A separate binary texture masks invalid voxels. |
| Animation | `nw_render/animation.py` | Render each selected snapshot once. Reuse its PNG during holds and publish a sequence with a timeline or encode an MP4. |
| Display | `numerixweave_viz/__init__.py` and `volume.py` | A frame handler swaps cached data. The volume shader samples a tiled float atlas; Blender 5.3 uses Cycles ray marching for thin domains. |
| Layer selection and staging | `prepare_layers.py`, `layer_worker.py`, `layer_scene.py`, `build_layer_scene.py` | The worker extracts two sets of cells independently. A separate layer manifest stores saved-time camera regions. Blender embeds layer geometry and keys visibility at saved frame boundaries. |
| Presentation | `numerixweave_viz/presentation.py` | Apply stages a view. Explicit render operators write local PNGs and check for collisions. |
| Preset rendering for other programs | `render_preset.py` | Check a JSON request, apply a preset in background Blender and write PNGs or an MP4. Progress goes to standard output. |
| Offline special cases | `raw_gp.py`, `assemble_parts.py`, `prepare_pvti.py` | Validate raw constitutive samples, merge owned mesh pieces, or spool native CELL volume slabs. |

## Scalar cache v1

The existing worker remains the writer. Both readers consume the same directory.
The scientific data stays in the cache. A separate [RenderSpec](../users/offscreen.md)
selects a view without changing field values, saved times or provenance.

```python
from nw_render import RenderSpec, load_cache

cache = load_cache("two-cells-cache")
spec = RenderSpec.from_dict({"view": "+z", "frame": 0})
frame = cache.load_frame(spec.frame)
print(cache.manifest["association"], frame["values"].shape)
```

`load_cache` checks the v1 scalar manifest, its local file references and the
ordered saved times. A single undated frame uses `[null]`. `load_frame` checks
the selected numeric arrays with pickle disabled. It returns native-endian
arrays and leaves metadata available in `cache.manifest`. Only load trusted
caches that fit in memory. Layer manifests use a separate format.

| Frame | NPZ arrays |
| --- | --- |
| Mesh | `vertices` has shape (V, 3). `triangles` contains zero-based integer indices with shape (T, 3). Each `values[t, j]` belongs to corner j of triangle t. A CELL surface or slice repeats the same value at all three corners. The optional boolean array `element_edges` has shape (T, 3). `element_edges[t, j]` is true if the side from corner j to the next corner of triangle t is an edge of an element. |
| Volume | `volume` is flattened with i fastest. `mask` marks valid voxels and is mandatory when requested by metadata. Use each frame's `dimensions`, `origin`, `spacing` and `bounds` because the grid can change over time. |

`element_edges` lets the Blender presets draw [lines between elements](../users/presentation.md#show-the-shape-of-a-surface).
A square face is two triangles, `[a, b, c]` and `[a, c, d]`. Its diagonal is not
an edge, so their entries are `[true, true, false]` and `[false, true, true]`.
Mark an edge in the triangles on both sides, because each draws half of the line.
Vertices may be shared or separate. Every frame needs the array when lines are
asked for. `prepare_cache.py` does not write it and the VTK renderer ignores it.

## Captions and an outline for layers

A program that writes a layer cache itself can add two things. `prepare_layers.py`
writes neither, and a cache without them looks as before.

- `caption` in an entry of `frames` in `layers.json` is the text of that frame. It
  replaces both fixed lines, so it must say what the colors stand for and which limits
  were used. It has 1 to 6 lines, separated by `\n`, with 1 to 100 printable characters
  each. Either every frame has one or none. The longest line sets the size of the text
  for all frames. With the `standard` palette the first layer is orange and the second
  blue, with `alternate` they are green and purple. The outline of the overlap is white.
- `outline_points`, numbers shaped (P, 3), and `outline_lines`, integer point numbers
  shaped (L, 2), in the NPZ file of a frame are drawn as thin gray lines, for example
  the edges of the whole part. The cut does not apply to them. A frame may have none.

Wrong captions and outlines are refused with the frame or file that has them.

## Support matrix

| Status | Path | Evidence and limits |
| --- | --- | --- |
| Tested | VTI CELL surface, slice, contour and volume; optional continuous POINT sampling | Axis-aligned 3D volumes with positive spacing. Anisotropic spacing and nonzero extents are covered. |
| Tested | VTU TET4, TET10, HEX8 and HEX20 volume sampling | Masked CELL and POINT probes on fixtures, including distorted and thin examples. Shape inversion is numerical. Convergence remains dataset-specific. |
| Tested | PVD playback, two thresholds on one scalar, two independently mapped fields, staged stills and animation | Clean-profile Blender smoke covers apply, custom controls, reopen and overwrite handling. |
| Tested within a restricted layout | Ghost-free PVTU, single-group multipart VTU and CELL PVTI Z slabs | Global ownership and matching piece fields are required for mesh assembly. Only the PVTI slab converter bounds conversion RAM by piece size. |
| Tested | VTU, VTI and PVD files written by the NumerixWeave tiprpo 0.6.0 writers | Small committed fixtures: field names, association, shapes, values, bounds, spacing and PVD times are checked against what was written. Larger meshes and other versions of the writers are not covered. |
| Tested | Reduced HEX8 scalar center export | The center at [0,0,0], reference weight 8, stays a CELL constant. A three-element quasi-static check preserved the solver samples and slice discontinuities. |
| Experimental | Optional eight-point scalar SPR for Hex8 and Hex20 | Requires real raw values, reference geometry, compatible GP ordering and a compatible tiprpo environment. Synthetic linear truth and a quasi-static Hex20 check cover specific inputs. General recovery accuracy remains unqualified. |
| Open | Hex20 27-point constitutive recovery | A 27-point mass table supplies no constitutive samples. The tested upstream recovery table lacks this case. |
| Open | General out-of-core PVTU, ghost overlap reconciliation and arbitrary PVTI tiling | These require verified ownership or bounded assembly beyond the supported layouts. |
| Open | Broad platform and visual qualification | Clean-profile verification here covers the specified macOS build. A successful render alone does not validate a scientific field or certify other Blender builds. |

Parameters such as opacity, density and emission control display. Use tuple-level, geometry and masked-domain checks to evaluate numerical correctness separately from rendered appearance.
