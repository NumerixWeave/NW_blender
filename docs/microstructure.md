# Microstructure showcase

These eight plates show NW Microgen atlas cases: voxel fields beside Hex8 meshes, interface-fitted Tet10 grains and laminates, and periodic spherical cavities and inclusions. They were rendered with the Blender scripts that ship in [NW_Microgen](https://github.com/NumerixWeave/NW_Microgen) (`blender/gallery.py`, `blender/gallery_paired.py`, `blender/gallery_quadratic.py` and `blender/gallery_spheres.py`). The full atlas, replay notes and remaining cases are in the [NW_Microgen gallery](https://github.com/NumerixWeave/NW_Microgen/blob/main/docs/gallery.md).

NW Blender is a separate add-on. It reads a VTK scalar field and builds a Blender scene with a caption, colorbar and saved-time playback. Microgen writes `rve-voxels.vti` and `rve-mesh.vtu` for the voxel and Hex8 recipes, and fitted Tet10 `fitted.vtu` bundles for the quadratic and sphere recipes. This add-on can import those VTI and VTU files when they carry a named scalar, then draw that field as a surface, slice, isosurface or sampled volume. The paired atlas layouts, reconstructed pore and sphere surfaces, and quadratic edge cutaways on this page come from the Microgen scripts.

The [render gallery](gallery.md) shows the synthetic field views this add-on produces.

## Voxel fields and Hex8 meshes

<div class="atlas wide" markdown>

<figure markdown>

[![Plain-weave voxel cells beside the matching Hex8 volume mesh](assets/gallery/microgen_plain_weave.webp)](assets/gallery/microgen_plain_weave.webp)

<figcaption>Voxel field beside its voxel-aligned Hex8 mesh: plain-weave.v1. Rendered with the NW_Microgen Blender scripts.</figcaption>

</figure>

<figure markdown>

[![Periodic polycrystal colored by grain on the voxel field and Hex8 mesh](assets/gallery/microgen_grains_periodic.webp)](assets/gallery/microgen_grains_periodic.webp)

<figcaption>Voxel field beside its voxel-aligned Hex8 mesh: grains.periodic.v1. Rendered with the NW_Microgen Blender scripts.</figcaption>

</figure>

<figure markdown>

[![Short-fiber clusters in a unit cell beside the Hex8 volume mesh](assets/gallery/microgen_fibers_short.webp)](assets/gallery/microgen_fibers_short.webp)

<figcaption>Voxel field beside its voxel-aligned Hex8 mesh: fibers.short.v1. Rendered with the NW_Microgen Blender scripts.</figcaption>

</figure>

</div>

## Interface-fitted Tet10

<div class="atlas wide" markdown>

<figure markdown>

[![Neper grain cube exterior and Tet10 cutaway with quadratic edges](assets/gallery/microgen_grains_neper.webp)](assets/gallery/microgen_grains_neper.webp)

<figcaption>Interface-fitted Tet10 plate: grains.neper.v1. Rendered with the NW_Microgen Blender scripts.</figcaption>

</figure>

<figure markdown>

[![Helically grooved grain tube exterior and Tet10 cutaway](assets/gallery/microgen_tube_neper.webp)](assets/gallery/microgen_tube_neper.webp)

<figcaption>Interface-fitted Tet10 plate: tube.neper.v1. Rendered with the NW_Microgen Blender scripts.</figcaption>

</figure>

<figure markdown>

[![Oblique laminate cube exterior and Tet10 cutaway](assets/gallery/microgen_laminate_oblique.webp)](assets/gallery/microgen_laminate_oblique.webp)

<figcaption>Interface-fitted Tet10 plate: laminate.oblique.v1. Rendered with the NW_Microgen Blender scripts.</figcaption>

</figure>

</div>

## Spherical cavities and inclusions

<div class="atlas wide" markdown>

<figure markdown>

[![Marked quadratic cavity surfaces beside a Tet10 volume cutaway](assets/gallery/microgen_strict_void.webp)](assets/gallery/microgen_strict_void.webp)

<figcaption>Strict periodic spherical cavities, marked quadratic surfaces and Tet10 cutaway. Rendered with the NW_Microgen Blender scripts.</figcaption>

</figure>

<figure markdown>

[![Marked quadratic inclusion surfaces beside a Tet10 volume cutaway](assets/gallery/microgen_strict_solid.webp)](assets/gallery/microgen_strict_solid.webp)

<figcaption>Strict periodic solid spherical inclusions, marked surfaces and Tet10 cutaway. Rendered with the NW_Microgen Blender scripts.</figcaption>

</figure>

</div>
