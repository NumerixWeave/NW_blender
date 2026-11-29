# Architecture and support

The add-on is a client of the saved output. Solver installation is optional for its normal import, conversion and playback paths. The workflows documented here have been checked on Blender 5.3.0 build `02f0899d78e3` on macOS.

| Stage | Code in the checkout | Data boundary |
| --- | --- | --- |
| Inspect and convert | `prepare_cache.py` dispatches to `numerixweave_viz/worker.py` in an external Python process | VTK and NumPy read source files. Preflight checks field association, per-frame consistency, finite values, geometry and range. |
| Cache | Scalar `manifest.json` plus numbered NPZ frames | Manifest records association, range, provenance and saved times. Mesh frames contain vertices, triangles and scalar samples. Volume frames contain a scalar grid and validity mask. |
| Display | `numerixweave_viz/__init__.py` and `volume.py` | A frame handler swaps cached data. The volume shader samples a tiled float atlas; Blender 5.3 uses Cycles ray marching for thin domains. |
| Layer selection and staging | `prepare_layers.py`, `layer_worker.py`, `layer_scene.py`, `build_layer_scene.py` | The worker extracts two sets of cells independently. A separate layer manifest stores saved-time camera regions. Blender embeds layer geometry and keys visibility at saved frame boundaries. |
| Presentation | `numerixweave_viz/presentation.py` | Apply stages a view. Explicit render operators write local PNGs and check for collisions. |
| Offline special cases | `raw_gp.py`, `assemble_parts.py`, `prepare_pvti.py` | Validate raw constitutive samples, merge owned mesh pieces, or spool native CELL volume slabs. |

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
