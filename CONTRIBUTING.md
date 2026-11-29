# Contributing to NW Blender

For bug reports, include your operating system, Blender version, worker Python
and VTK versions, and the operator or command that failed. Share a small
synthetic input if possible. Do not upload proprietary simulation data,
private file paths, Blender preferences or license keys.

For code changes, start with the [architecture](docs/developers/architecture.md)
and follow the [testing guide](docs/developers/testing.md). Add a focused
regression test and document user-visible changes. For visualization or
conversion bugs, include the expected field association, value range and
coordinates; a screenshot alone cannot distinguish a rendering problem from a
field conversion error.

Only include code and assets you have permission to contribute under the
[project license](LICENSE). Keep generated caches, renders, environments and
installation ZIPs out of patches.
