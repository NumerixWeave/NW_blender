# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Composite validated, cell-centered scalar caches by volume ray casting."""

import numpy as np
import vtk
from vtk.util.numpy_support import numpy_to_vtk

from .spec import RenderSpec, colors, normalized


def _unit_distance(manifest, frame):
    # A changing grid must not change the opacity per unit of model length.
    first = manifest.get("frames", [{}])[0]
    spacing = np.asarray(first.get("spacing", manifest.get("spacing", frame["spacing"])))
    if (
        spacing.shape != (3,)
        or spacing.dtype.kind not in "iuf"
        or not np.isfinite(spacing).all()
        or (spacing <= 0).any()
    ):
        raise ValueError("Expected positive, finite first-grid spacing for volume opacity")
    return float(spacing.min())


def make_volume(manifest, frame, spec: RenderSpec):
    """Build a vtkVolume, or leave only the background and overlays if transparent."""
    mask = frame.get("mask")
    low, high = spec.volume_opacity
    if (mask is not None and not mask.any()) or low == high == 0:
        return None

    values = normalized(frame["volume"], spec.scalar_range or manifest["range"]).astype(np.float32)
    if mask is not None and not mask.all():
        # Fill from a valid sample so masked values cannot change even the
        # texture range. The separate binary mask controls visibility below.
        values[mask == 0] = values[mask.argmax()]
    else:
        mask = None
    if (low == 0 and not values.any()) or (high == 0 and values.min() == 1):
        return None

    # VTK dimensions count grid points. Cache dimensions count cells, already
    # flattened i-fastest. Cell scalars preserve the full bounds even at n=1.
    grid = vtk.vtkImageData()
    grid.SetDimensions(*(int(n) + 1 for n in frame["dimensions"]))
    grid.SetOrigin(*frame["origin"])
    grid.SetSpacing(*frame["spacing"])
    grid.GetCellData().SetScalars(numpy_to_vtk(values, deep=True))

    mapper = vtk.vtkGPUVolumeRayCastMapper()
    mapper.SetInputData(grid)
    mapper.SetScalarModeToUseCellData()
    mapper.SetBlendModeToComposite()
    mapper.AutoAdjustSampleDistancesOff()
    # VTK starts one step inside the grid. Stay just below a quarter cell
    # so every fourth sample of an axis-aligned ray avoids the cell face.
    mapper.SetSampleDistance(float(min(frame["spacing"])) * 0.25 * (1 - 1e-4))
    mapper.UseJitteringOff()
    if mask is not None:
        # The binary mask texture uses 0 outside and 255 inside. A physical
        # zero can then contribute any color and opacity on the transfer ramp.
        valid = vtk.vtkImageData()
        valid.CopyStructure(grid)
        valid.GetCellData().SetScalars(numpy_to_vtk(mask.astype(np.uint8) * 255, deep=True))
        mapper.SetMaskInput(valid)
        mapper.SetMaskTypeToBinary()

    rgb = vtk.vtkColorTransferFunction()
    anchors = np.linspace(0, 1, 4)
    for t, color in zip(anchors, colors(anchors, (0, 1), spec.palette)):
        rgb.AddRGBPoint(t, *(color / 255))
    alpha = vtk.vtkPiecewiseFunction()
    alpha.AddPoint(0, low)
    alpha.AddPoint(1, high)
    prop = vtk.vtkVolumeProperty()
    prop.SetColor(rgb)
    prop.SetScalarOpacity(alpha)
    prop.SetScalarOpacityUnitDistance(spec.volume_unit_distance or _unit_distance(manifest, frame))
    prop.SetInterpolationTypeToNearest()
    prop.ShadeOff()
    volume = vtk.vtkVolume()
    volume.SetMapper(mapper)
    volume.SetProperty(prop)
    return volume
