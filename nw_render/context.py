# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Select an offscreen VTK window without opening a desktop window."""

import os
import sys

import vtk


def make_window():
    # On older X-only builds Render() can abort the process without DISPLAY.
    # On Linux prefer EGL for batch jobs, even when X forwarding is available.
    if sys.platform.startswith("linux"):
        requested = os.environ.get("VTK_DEFAULT_OPENGL_WINDOW")
        if requested == "vtkOSOpenGLRenderWindow" and hasattr(vtk, "vtkOSOpenGLRenderWindow"):
            window = vtk.vtkOSOpenGLRenderWindow()
        elif requested in (None, "vtkEGLRenderWindow") and hasattr(vtk, "vtkEGLRenderWindow"):
            window = vtk.vtkEGLRenderWindow()
            index = os.environ.get("NW_EGL_DEVICE_INDEX")
            if index is not None:
                if not index.isdecimal() or int(index) >= window.GetNumberOfDevices():
                    raise RuntimeError("NW_EGL_DEVICE_INDEX must identify an available EGL device")
                window.SetDeviceIndex(int(index))
        else:
            raise RuntimeError(
                "Linux offscreen rendering needs a VTK build with EGL (try vtk>=9.4) "
                "or VTK_DEFAULT_OPENGL_WINDOW=vtkOSOpenGLRenderWindow with OSMesa. "
                "Cache preparation and validation do not need a graphics context."
            )
    else:
        window = vtk.vtkRenderWindow()
    window.SetOffScreenRendering(True)
    return window
