# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Offscreen, unlit PNGs from validated NW scalar frames."""

import math
from pathlib import Path

import numpy as np
import vtk
from vtk.util.numpy_support import numpy_to_vtk

from .context import make_window
from .spec import RenderSpec, colors


def _mesh_actor(manifest, frame, spec):
    mode = manifest["mode"]
    if mode not in ("surface", "slice", "isosurface"):
        raise ValueError(f"VTK mesh rendering does not support mode {mode!r}")

    vertices = frame["vertices"]
    indices = frame["triangles"].reshape(-1)
    values = frame["values"]
    # The worker averages CELL data onto points before isosurface extraction.
    flat = manifest["association"] == "CELL" and mode != "isosurface"
    if flat:
        samples = values[:, 0]
    else:
        # Split shared vertices so distinct corner samples survive. Interpolate
        # the mapped colors, as for the add-on's CORNER color attribute.
        vertices = vertices[indices]
        indices = np.arange(len(vertices), dtype=np.int64)
        samples = values.reshape(-1)

    points = vtk.vtkPoints()
    points.SetData(numpy_to_vtk(np.asarray(vertices, dtype=np.float64), deep=True))
    polygons = vtk.vtkCellArray()
    polygons.SetData(3, numpy_to_vtk(np.asarray(indices, dtype=np.int64), deep=True))
    mesh = vtk.vtkPolyData()
    mesh.SetPoints(points)
    mesh.SetPolys(polygons)
    rgb = colors(samples, spec.scalar_range or manifest["range"], spec.palette)
    data = mesh.GetCellData() if flat else mesh.GetPointData()
    data.SetScalars(numpy_to_vtk(rgb, deep=True))

    mapper = vtk.vtkPolyDataMapper()
    mapper.SetInputData(mesh)
    mapper.SetColorModeToDirectScalars()
    if flat:
        mapper.SetScalarModeToUseCellData()
    else:
        mapper.SetScalarModeToUsePointData()
    actor = vtk.vtkActor()
    actor.SetMapper(mapper)
    actor.GetProperty().LightingOff()
    return actor


def _set_camera(renderer, bounds, spec):
    camera = renderer.GetActiveCamera()
    camera.ParallelProjectionOn()
    if spec.camera is not None:
        camera.SetPosition(*spec.camera.position)
        camera.SetFocalPoint(*spec.camera.target)
        camera.SetViewUp(*spec.camera.up)
        camera.SetParallelScale(spec.camera.parallel_scale)
    else:
        # Fit the projection of the sequence bounds, even for empty iso frames.
        low, high = np.asarray(bounds, dtype=float).reshape(3, 2).T
        center = (low + high) / 2
        half = (high - low) / 2
        if spec.view == "iso":
            offset = np.array([1.4, -1.8, 1.3])
        else:
            offset = np.eye(3)["xyz".index(spec.view[1])]
            if spec.view[0] == "-":
                offset = -offset
        offset /= np.linalg.norm(offset)
        up = (0, 1, 0) if spec.view in ("+z", "-z") else (0, 0, 1)
        right = np.cross(up, offset)
        right /= np.linalg.norm(right)
        up = np.cross(offset, right)
        aspect = spec.width / spec.height
        # Reserve margins above and below the projected bounds for annotations.
        coverage = 0.72 if spec.caption or spec.legend else 0.9
        scale = max(abs(right) @ half / aspect, abs(up) @ half) / coverage
        distance = 4 * math.hypot(*half) or 1.0
        camera.SetPosition(*(center + offset * distance))
        camera.SetFocalPoint(*center)
        camera.SetViewUp(*up)
        camera.SetParallelScale(scale or 1.0)
    renderer.ResetCameraClippingRange(bounds)


def _legend(limits, spec, ink):
    lo, hi = map(float, limits)
    # VTK interpolates ticks from hi - lo and formats them with %g. For
    # overflow or very close endpoints, show the exact range as a title.
    count = 1 if lo == hi else (3 if spec.width < 480 else 5)
    ticks = np.linspace(lo, hi, count) if math.isfinite(hi - lo) else ()
    label_format = "%.5g"
    use_title = len({label_format % t for t in ticks}) < count
    scale = (0.0, 1.0) if use_title else (lo, hi)
    rgba = np.full((256, 4), 255, dtype=np.uint8)
    rgba[:, :3] = colors(np.linspace(*scale, len(rgba)), scale, spec.palette)
    table = vtk.vtkLookupTable()
    table.SetTableRange(*scale)
    table.SetTable(numpy_to_vtk(rgba, deep=True))
    bar = vtk.vtkScalarBarActor()
    bar.SetLookupTable(table)
    bar.SetMaximumNumberOfColors(len(rgba))
    bar.SetOrientationToHorizontal()
    bar.SetPosition(0.15, 0.025)
    bar.SetWidth(0.70)
    bar.SetHeight(0.09)
    if use_title:
        bar.SetTitle(f"{lo} to {hi}")
        bar.SetTitleRatio(1.0)
        bar.SetNumberOfLabels(0)
        label = bar.GetTitleTextProperty()
    else:
        bar.SetLabelFormat(label_format)
        bar.SetNumberOfLabels(count)
        label = bar.GetLabelTextProperty()
    label.SetColor(*ink)
    label.ShadowOff()
    label.ItalicOff()
    label.BoldOff()
    return bar


def _caption(manifest, index, ink):
    time = manifest["times"][index]
    field = manifest["field"]
    component = manifest["component"]
    unit = manifest.get("field_unit")
    if isinstance(unit, dict) and unit.get("label"):
        field += f" [{unit['label']}]"
    association = manifest["association"]
    if manifest.get("mode") == "isosurface" and association == "CELL":
        association = "CELL averaged to POINT"
    detail = f"component {component}" if str(component).isdecimal() else str(component)
    if manifest.get("derived"):
        detail = "von Mises"
    label = f"{field}  |  {association}  |  {detail}"
    if time is not None:
        label += f"  |  t = {time} (source units)"
    text = vtk.vtkTextActor()
    text.SetInput(label)
    text.SetTextScaleModeToProp()
    text.GetPositionCoordinate().SetCoordinateSystemToNormalizedViewport()
    text.SetPosition(0.035, 0.92)
    text.SetPosition2(0.93, 0.045)
    text.GetTextProperty().SetColor(*ink)
    return text


def _frame_renderer(manifest, frame, spec, on_error):
    if (spec.caption or spec.legend) and min(spec.width, spec.height) < 32:
        raise ValueError("Caption or legend requires width and height of at least 32 pixels")
    renderer = vtk.vtkRenderer()
    renderer.AddObserver("ErrorEvent", on_error)
    renderer.SetBackground(*spec.background)
    if manifest["mode"] == "volume":
        from .vtk_volume import make_volume

        actor = make_volume(manifest, frame, spec)
    else:
        actor = _mesh_actor(manifest, frame, spec)
    if actor is not None:
        actor.GetMapper().AddObserver("ErrorEvent", on_error)
        renderer.AddViewProp(actor)
    _set_camera(renderer, manifest["bounds"], spec)
    ink = (0.0,) * 3 if np.dot(spec.background, (0.299, 0.587, 0.114)) > 0.5 else (1.0,) * 3
    if spec.legend:
        renderer.AddViewProp(_legend(spec.scalar_range or manifest["range"], spec, ink))
    if spec.caption:
        renderer.AddViewProp(_caption(manifest, spec.frame, ink))
    return renderer


def _write_png(window, output, on_error):
    capture = vtk.vtkWindowToImageFilter()
    capture.AddObserver("ErrorEvent", on_error)
    capture.SetInput(window)
    capture.SetInputBufferTypeToRGB()
    capture.ReadFrontBufferOff()
    capture.ShouldRerenderOff()
    writer = vtk.vtkPNGWriter()
    writer.AddObserver("ErrorEvent", on_error)
    writer.SetInputConnection(capture.GetOutputPort())
    writer.SetFileName(str(output))
    writer.Write()
    if writer.GetErrorCode() or not output.is_file() or not output.stat().st_size:
        raise OSError("VTK could not write the rendered PNG")


class RenderSession:
    """Own one offscreen window from the first valid frame until context exit."""

    def __init__(self):
        self.window = None
        self._active = False

    def __enter__(self):
        if self._active:
            raise RuntimeError("RenderSession is already active")
        self._active = True
        return self

    def __exit__(self, *exc):
        self._active = False
        window, self.window = self.window, None
        if window is not None:
            window.Finalize()

    def render_png(self, manifest, frame, spec: RenderSpec, output: Path):
        """Render one frame into a caller-owned scratch path."""
        if not self._active:
            raise RuntimeError("Use RenderSession as a context manager")

        # VTK often reports failures as events instead of Python exceptions.
        errors = []

        @vtk.calldata_type(vtk.VTK_STRING)
        def on_error(source, event, detail=None):
            errors.append(f"{source.GetClassName()}: {detail or event}")

        renderer = _frame_renderer(manifest, frame, spec, on_error)
        if self.window is None:
            self.window = make_window()
            self.window.SetMultiSamples(0)
        window = self.window
        observer = window.AddObserver("ErrorEvent", on_error)
        try:
            window.SetSize(spec.width, spec.height)
            window.AddRenderer(renderer)
            if not errors:
                window.Render()
            if not errors:
                _write_png(window, output, on_error)
        finally:
            # Detach the entire scene, including the camera, overlays and
            # mapper inputs. Only the window and its GL context span frames.
            window.RemoveRenderer(renderer)
            window.RemoveObserver(observer)
        if errors:
            raise RuntimeError(f"VTK rendering failed: {errors[0]}")


def render_png(manifest, frame, spec: RenderSpec, output: Path):
    """Render a still with a dedicated offscreen window."""
    with RenderSession() as session:
        session.render_png(manifest, frame, spec, output)
