# Changelog

## 0.5.0 - 2026-12-31

- Add a microstructure showcase page with eight NW_Microgen atlas plates and a note on how this add-on relates to those VTK outputs.
- Add `render_preset.py`, which draws a prepared cache with a presentation preset
  in background Blender. Another program starts it with a JSON request and reads
  its progress. It writes numbered PNGs or one H.264 MP4.
- Add an optional light and optional lines between elements for surfaces and
  slices, in the custom preset and in `render_preset.py`. The light keeps the hue
  and limits how dark a face gets. Lines need the new optional cache array
  `element_edges`. A request can also place the caption and colorbar below the view.
- Add an optional caption for each frame and an optional outline of the part to
  layer caches, and the key `cut` to `render_preset.py`, which cuts the layers at a
  coordinate or not at all. Caches and requests without them give the same pictures.
- Read and validate scalar v1 caches with NumPy and a versioned RenderSpec.
- Render a saved surface, slice, isosurface or masked volume to a PNG with VTK offscreen.
- Animate cached series as numbered PNGs with a timeline or an H.264 MP4. Honor
  cached holds and keep framing and scalar limits fixed across snapshots.
- Reuse one offscreen VTK window per animation. Add Linux EGL device checks
  and benchmarks comparing the decoded images and cost of both rendering paths.

## Public beta - 2026-12-09

- Add a test that converts VTU, VTI and PVD files written by the NumerixWeave
  tiprpo 0.6.0 writers.
- Add a ruff configuration and a lint step to the CI workflow; format the
  Python files.
- Document the supported worker Python versions and the tested Blender
  versions and operating systems.
- State in the conversion guide that `nw-raw-gp-v1` is this add-on's own input
  contract and that no released NumerixWeave application writes it yet.
- Name Shmuel Osovski as the add-on author and copyright holder.

## 0.4.1

### Fixed

Some thin Hex8 volumes with small coordinates lost valid material in the VTK
probe used for VTU volume sampling. A meter-scale case on VTK 9.6.1 masked the
upper two of four sampling planes. Samples the probe already accepts are
unchanged. Missing samples are now revisited, and a sample is accepted only if
all of these hold:

1. A second probe with a computed tolerance proposes it as a candidate. Its
   values and validity flags are never used directly.
2. An independent static cell locator finds a containing cell without widening
   the world-coordinate tolerance.
3. VTK's `EvaluatePosition` reports the point inside that cell.
4. The returned reference coordinates are finite and inside the element domain:
   within [0, 1] for Hex8 and Hex20, nonnegative with a sum of at most 1 for
   Tet4 and Tet10, with a fixed allowance of 1e-12 for roundoff. This check is
   needed because VTK can report "inside" for a point slightly outside a
   sheared hexahedron or tetrahedron.
5. A CELL field takes the confirmed cell's value; a POINT field uses VTK's
   interpolation weights. Otherwise the sample stays masked.

This avoids a global tolerance increase and avoids a Python containment test
for every empty voxel of a sparse volume. It does not prove exact containment:
the candidate probe can still miss a point, samples accepted at the first pass
keep their earlier behavior, and inversion for quadratic elements has
geometry-dependent numerical error. Inverted or degenerate meshes are not
repaired.

### Checks

- With VTK 9.6.1, all existing tests passed, including native Hex20 and Tet10.
  A thin solver-derived CELL stress field and POINT velocity field recovered
  all 12,288 samples, with previously accepted values unchanged.
- In a meter-scale gap case, all 4,096 outside samples stayed invalid and all
  4,096 valid CELL zero values stayed valid. The POINT affine-reference error
  was 2.1e-14.
- With VTK 9.3.1, 46 tests passed, including six new thin-volume, gap and
  boundary cases. Deterministic fault injection (suppressing valid strict
  samples and proposing outside candidates) confirmed that the containment
  checks reject outside candidates. These are injection tests, not evidence of
  a native VTK failure. The native Float32 single-Hex8 thin-box failure
  reproduces on VTK 9.6.1 but not on 9.3.1.
- In Blender 4.3.2, a synthetic cache import, a Cycles render and a saved-scene
  reload passed.

### Performance

One run each on two distant Hex8 cells (0.39 % occupancy, largest grid 128^3,
2,097,152 samples), each in a fresh process. Masks and values are identical to
0.4 for this case. These numbers are not a general speed claim.

| Environment and grid | 0.4 wall time, peak child memory | 0.4.1 wall time, peak child memory |
| --- | --- | --- |
| VTK 9.6.1, 128^3 | 1.044 s, 250.8 MiB | 1.062 s, 286.8 MiB |
| VTK 9.3.1, 64^3 | 0.4354 s, 115.40 MiB | 0.3878 s, 119.39 MiB |
| VTK 9.3.1, 128^3 | 0.5228 s, 148.08 MiB | 0.5791 s, 184.09 MiB |

An unfiltered Python fallback over every voxel took 1.538 s at 128^3 on VTK
9.6.1. Larger meshes, very sparse curved domains and the 16-million-voxel
limit were not benchmarked. The memory option remains an estimate, not an
operating-system cap.

### Limits

Only one solver-derived check was made, with a six-step full-Hex8 run. It is
not a validation of a solver, a certification of production performance, or
broad Blender installation coverage. No integration-point recovery was added,
and reduced or full integration cannot be inferred from a VTU file alone. The
quadratic inverse-mapping caveats of 0.4 remain. All bundled fixtures, caches
and previews are synthetic.
