# Render gallery

These 18 existing renders use deterministic synthetic data. Each image opens at its original resolution. The captions identify the field operation so you can distinguish a contour, an exterior surface and a volume of the same data.

Microstructure atlas plates rendered with the NW_Microgen Blender scripts are on the [microstructure showcase](microstructure.md).

## Structured-grid surfaces

<div class="atlas" markdown>

<figure markdown>

[![Four cell values on the exterior of a rectangular slab](assets/gallery/preview_frame1.png)](assets/gallery/preview_frame1.png)

<figcaption>At saved time 0.25, the exterior uses the first four CELL scalar values (0–3) on a shared range of 0–13.</figcaption>

</figure>

<figure markdown>

[![The same slab in the yellow end of the ramp](assets/gallery/preview_frame2.png)](assets/gallery/preview_frame2.png)

<figcaption>At 0.75, each cell has increased by 10. Keeping the range fixed makes the two frames comparable.</figcaption>

</figure>

</div>

## Level sets and volumes

<div class="atlas" markdown>

<figure markdown>

[![Small cyan sphere at the first saved time](assets/gallery/isosurface_frame1.png)](assets/gallery/isosurface_frame1.png)

<figcaption>The 0.35 density contour of the synthetic VTI sphere at time 0.125. CELL density is averaged onto vertices before contouring.</figcaption>

</figure>

<figure markdown>

[![Larger shaded sphere at the second saved time](assets/gallery/isosurface_frame2.png)](assets/gallery/isosurface_frame2.png)

<figcaption>The same contour at 0.375. The fixture increased the radial scale from 0.65 to 0.9.</figcaption>

</figure>

<figure markdown>

[![Compact glowing density volume](assets/gallery/volume_frame1.png)](assets/gallery/volume_frame1.png)

<figcaption>The first sphere rendered as a participating volume. The visible color integrates density along the viewing ray.</figcaption>

</figure>

<figure markdown>

[![Wider glowing density volume](assets/gallery/volume_frame2.png)](assets/gallery/volume_frame2.png)

<figcaption>The second sphere with the same 0–1 input range and transfer settings. Its diffuse boundary differs from the sharply defined level set.</figcaption>

</figure>

<figure markdown>

[![First animation frame of the small density volume](assets/gallery/volume_animation_0001.png)](assets/gallery/volume_animation_0001.png)

<figcaption>Saved animation output for the first sphere after reopening the volume scene.</figcaption>

</figure>

<figure markdown>

[![Second animation frame of the enlarged density volume](assets/gallery/volume_animation_0002.png)](assets/gallery/volume_animation_0002.png)

<figcaption>The second image of that PNG sequence confirms that playback advanced to the larger sphere.</figcaption>

</figure>

</div>

## Unstructured-grid sampling

<div class="atlas" markdown>

<figure markdown>

[![Two separated colored cells on either side of a dark gap](assets/gallery/vtu_cell_mask.png)](assets/gallery/vtu_cell_mask.png)

<figcaption>The left cell has a valid zero value; the right cell has a higher value. The gap is outside the mesh and masked.</figcaption>

</figure>

<figure markdown>

[![Blue and yellow gradient in the first sampled VTU volume](assets/gallery/vtu_point_frame1.png)](assets/gallery/vtu_point_frame1.png)

<figcaption>The nodal field named linear is sampled at voxel centers for the first saved VTU state, time 0.2.</figcaption>

</figure>

<figure markdown>

[![Brighter second VTU volume](assets/gallery/vtu_point_frame2.png)](assets/gallery/vtu_point_frame2.png)

<figcaption>The second state at time 0.9 uses the same source field and shared range.</figcaption>

</figure>

<figure markdown>

[![Teal and yellow regions in a top-down orthographic view](assets/gallery/volume_orientation.png)](assets/gallery/volume_orientation.png)

<figcaption>An asymmetric VTI orientation check. The higher-valued right-hand region has more red and less blue than the left.</figcaption>

</figure>

</div>

## Quadratic elements and a thin domain

<div class="atlas" markdown>

<figure markdown>

[![Smooth blue-to-yellow surface on a distorted hexahedron](assets/gallery/hex20_surface.png)](assets/gallery/hex20_surface.png)

<figcaption>The nodal linear field on a distorted Hex20 boundary with two surface subdivisions.</figcaption>

</figure>

<figure markdown>

[![Diffuse scalar gradient inside the distorted Hex20](assets/gallery/hex20_volume.png)](assets/gallery/hex20_volume.png)

<figcaption>The same nodal field sampled on a 24 × 24 × 24 regular grid. Empty voxels are masked.</figcaption>

</figure>

<figure markdown>

[![Gradient across the faces of a distorted tetrahedron](assets/gallery/tet10_surface.png)](assets/gallery/tet10_surface.png)

<figcaption>A distorted Tet10 boundary colored by the same linear coordinate field.</figcaption>

</figure>

<figure markdown>

[![Tapered tetrahedral volume with a color gradient](assets/gallery/tet10_volume.png)](assets/gallery/tet10_volume.png)

<figcaption>The Tet10 interior sampled at 24 × 24 × 24 voxel centers. Sampling resolution controls how much of the narrow tip survives.</figcaption>

</figure>

<figure markdown>

[![Long narrow slab with a blue-to-yellow gradient](assets/gallery/thin_repro_preview.png)](assets/gallery/thin_repro_preview.png)

<figcaption>A synthetic thin Hex8 mesh colored by a sampled nodal field. This regression exercises valid voxel coverage across the thickness.</figcaption>

</figure>

</div>

## Two-field cutaway

<div class="atlas" markdown>

<figure markdown>

[![Orange and blue selected boundaries with an outlined overlapping cell](assets/gallery/cutaway.png)](assets/gallery/cutaway.png)

<figcaption>Presentation preset applied to two synthetic nodal fields. The middle selection meets both thresholds and has a white outline. The Y cut opens the selected boundaries.</figcaption>

</figure>

</div>
