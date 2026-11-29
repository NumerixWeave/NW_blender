# Writer-output fixtures

Small files written by the NumerixWeave `tiprpo` 0.6.0 post-processing writers,
used by `tests/test_tiprpo_interop.py`. They are checked in as written; do not
edit them by hand.

| File | Writer | Content |
| --- | --- | --- |
| `mesh_0000.vtu`, `mesh_0001.vtu` | `tiprpo.post.mesh.vtu_writer.VTUWriter.write_vtu` | Two Hex8 cells sharing a face (12 points). Point data `temperature` (scalar) and `displacement` (3 components), cell data `level`. Raw appended Float32 data. |
| `series.pvd` | `VTUWriter.write_pvd` | Two saved states at times 0.0 and 0.5. |
| `voxel.vti` | `tiprpo.post.voxel.vti_writer.VTIWriter.write` | Two voxels (2 x 1 x 1) with origin (1, 2, 3) and spacing (0.5, 0.25, 2). Cell data `level` (scalar) and `vec` (3 components). Written with VTK 9.6.1. |

The values follow simple formulas that the test restates: with `s = 1` for the
first step and `s = 2` for the second and `x` the point x coordinate,
`temperature = s * x + 10 * (s - 1)`, `displacement = (0.1 * s * x, 0, 0)`,
`level = [0, 1]` then `[1, 3]`; in the VTI, `level = [1, 2]` and
`vec = level * (1, 2, 3)`.

To regenerate them, write the same arrays with the writers named above from an
environment that has `tiprpo`, then update the hashes the release tooling keeps
for the two binary `.vtu` files.
