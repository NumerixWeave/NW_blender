# Fields, meshes and conversion

Choose the association before choosing a view. **CELL** assigns one tuple to every cell and can preserve jumps at shared faces. **POINT** assigns values to nodes and interpolates within cells. A vector component is zero-based. Select `magnitude` for a vector norm or `dominant` for a categorical phase index. A stress invariant requires an explicit Cauchy tensor layout.

## Choose an extraction

| View | What the displayed value means |
| --- | --- |
| Outer surface or plane slice | A CELL value belongs to its source cell. A POINT value is interpolated on the surface or plane. |
| Isosurface | A level set of a continuous scalar. CELL input is first averaged to points, which can move a boundary. A second level uses the **same** field. Tagged reduced Hex8 center samples and categorical dominant labels are refused. |
| VTI volume | Native 3D axis-aligned CELL grid at its stored spacing and origin. Continuous POINT scalars need explicit `--sample-vti-points` to sample cell centers. |
| VTU volume | Explicitly samples a regular grid at voxel centers. CELL uses the containing cell's value. POINT uses shape interpolation. A validity mask keeps outside-domain voxels transparent. A rendered pixel composites many samples. |

Use the source PVD to retain saved times. Each ordinary entry references a local dataset with a strictly increasing timestamp. The default is one frame per saved snapshot. `--time-step` sets model-time units per Blender frame and holds the latest available snapshot. `--time-window START END` selects saved times inclusively. No intermediate physical state is reconstructed.

## Convert large meshes offline

Run these commands using the worker environment. Inspect the actual field names before substituting your own.

```sh
python prepare_cache.py inspect series.pvd
python prepare_cache.py series.pvd --output cache-volume --field displacement --association POINT --component magnitude --mode volume --resample-vtu --volume-resolution 96 96 64 --memory-mib 1024
```

The worker checks the series and shared range, then writes frames. Each ordinary source frame and its working arrays must fit in RAM. The memory option estimates conversion cost after reading the mesh. It cannot enforce a process-wide cap. Start with a small voxel grid, then compare a finer run against a geometric slice across the thinnest feature of interest. Record dimensions, range, association and masked coverage before interpreting differences. Blender builds a full texture atlas for a volume frame, including tile padding, with a limit of 16,777,216 pixels and 16,384 per side.

| Partition layout | Entry point | Memory and ownership |
| --- | --- | --- |
| Ghost-free PVTU with global point and cell IDs | Ordinary `prepare_cache.py` | Merges an entire frame. Shared IDs must agree on geometry and field values. |
| PVD with one group and a stable set of contiguous VTU part IDs | `python assemble_parts.py grouped.pvd new-frames`, then convert `new-frames/series.pvd` | Full-frame assembly. Ambiguous ownership and nonzero ghost flags are refused. |
| Axis-aligned PVTI with complete, nonoverlapping XY slabs stacked in Z | `python prepare_pvti.py slabs.pvti --field density --output new-cache` | One CELL volume snapshot. Reads a piece at a time and spools arrays to disk. Provide space for both uncompressed arrays and the cache. |

Partition references must stay inside the manifest directory tree. Arrays with unknown units remain in model units. A field-unit override changes the label only. Before applying signed displacement warp to a VTU, establish whether its stored coordinates are already deformed.

## Reduced Hex8 and stress fields

For a validated reduced Hex8 raw snapshot, run `python raw_gp.py snapshot.npz --center-cells new.vtu`. Each element contributes its own recorded center value with reference weight 8. Convert the resulting CELL field as a surface, slice or CELL volume to retain discontinuities. The raw input contract and optional eight-point recovery are described below.

For von Mises stress, explicitly choose symmetric Cauchy stress with nine row-major entries or six physical components ordered xx, yy, zz, xy, xz, yz. The worker computes the invariant on each source tuple. Given cell-mean stress tensors, the result is the invariant of each cell's mean tensor.

## Raw constitutive GP contract
No released NumerixWeave application writes this format yet; `nw-raw-gp-v1` is this add-on's own input contract.

`python raw_gp.py snapshot.npz` validates one scalar snapshot stored with NumPy. Use scalar Unicode strings for `schema=nw-raw-gp-v1`, `association=CONSTITUTIVE_GP`, `node_order=VTK`, `configuration=reference`, `element`, `rule`, `field` and `unit`. Supply finite reference mesh `points[N,3]`, zero-based integer VTK `cells[E,8 or 20]`, natural coordinates `gp_reference[G,3]` on the reference cube [-1,1]³, and raw `values[E,G]` in that exact GP order. Declare the **executed constitutive quadrature**. Cell means and mass-integration metadata cannot supply these samples.

For `gauss-2x2x2`, coordinates are ±1/√3. Hex8 enumerates z fastest, then y, then x. Hex20 enumerates x fastest, then y, then z. Axes start at their negative coordinate. Reduced Hex8 accepts `gauss-center` for validation and cell-constant export. Use uppercase `HEX8` or `HEX20`. The optional command `python raw_gp.py snapshot.npz --recover new.vtu` calls the installed tiprpo CPU linear patch recovery for eight-point inputs and writes a point field named `FIELD_SPR`. It verifies the installed quadrature coordinates before recovery. SPR requires eight-point input. For one-point Hex8 use the cell-constant export above.

## Volume transfer function

For scalar `s` and shared range `[lo,hi]`, the texture stores `u = clamp((s-lo)/(hi-lo),0,1)`. A constant range produces zero opacity; choose explicit fixed limits to reveal a constant field. Controls:

- **Opacity cutoff** `c`: values at/below `c` become transparent.
- **Opacity gamma** `g`: `a = max((u-c)/(1-c),0)^g`.
- **Optical depth scale** `D`: shader density is `a*D/L`.
- **Emission scale** `E`: emission strength is `a*E/L` with color from the scalar ramp.

`L` is the displayed domain diagonal. This normalization makes optical depth approximately independent of the explicit Display scale; these controls are artistic visualization parameters, not physical attenuation coefficients. The camera and bounds preserve the source's aspect ratio. Click **Update display / transfer function** after changing these controls without reconverting the source. Rebuild for a different field/range/geometry mode.

Volume colors are emission/scattering/absorption composited along each camera ray. A rendered pixel therefore does **not** represent one scalar sample; the colorbar describes the input transfer ramp, not an invertible pixel-to-scalar legend. Use a slice for quantitative scalar reading. Source/model spatial and temporal units remain unspecified unless independently verified from the solver.
