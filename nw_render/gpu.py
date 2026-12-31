# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Match a single CUDA-visible GPU to an EGL device without assuming shared ordinals."""

import ctypes as c
import os
import platform
import uuid

# Khronos EGL_EXT_device_query, EGL_EXT_device_persistent_id and EGL_NV_device_cuda.
_EGL_DEVICE = 0x322C
_EGL_UUID = 0x335C
_EGL_CUDA = 0x323A
_EGL_EXTENSIONS = 0x3055


def cuda_device():
    """Resolve the device *after* CUDA_VISIBLE_DEVICES and scheduler remapping."""
    api = c.CDLL("libcuda.so.1")

    def call(name, *args):
        status = getattr(api, name)(*args)
        if status:
            raise RuntimeError(f"{name} failed with CUDA driver status {status}")

    call("cuInit", 0)
    count = c.c_int()
    call("cuDeviceGetCount", c.byref(count))
    if count.value != 1:
        raise RuntimeError(f"Expected one CUDA-visible GPU, found {count.value}")
    device = c.c_int()
    call("cuDeviceGet", c.byref(device), 0)
    name = c.create_string_buffer(256)
    call("cuDeviceGetName", name, len(name), device)
    identifier = c.create_string_buffer(16)
    call("cuDeviceGetUuid_v2", identifier, device)
    driver = c.c_int()
    call("cuDriverGetVersion", c.byref(driver))
    return {
        "name": name.value.decode(),
        "uuid": str(uuid.UUID(bytes=identifier.raw)),
        "cuda_device": device.value,
        "cuda_driver_api": driver.value,
    }


class EGL:
    """Use the process's EGL dispatcher for enumeration and live display checks."""

    def __init__(self):
        self.lib = c.CDLL("libEGL.so.1")
        self.lib.eglGetCurrentDisplay.restype = c.c_void_p
        self.lib.eglGetProcAddress.argtypes = [c.c_char_p]
        self.lib.eglGetProcAddress.restype = c.c_void_p

    def _proc(self, name, result, *args):
        address = self.lib.eglGetProcAddress(name.encode())
        if not address:
            raise RuntimeError(f"Required EGL extension entry point {name} unavailable")
        return c.CFUNCTYPE(result, *args)(address)

    def devices(self):
        query = self._proc(
            "eglQueryDevicesEXT", c.c_uint, c.c_int, c.POINTER(c.c_void_p), c.POINTER(c.c_int)
        )
        count = c.c_int()
        if not query(0, None, c.byref(count)) or count.value <= 0:
            raise RuntimeError("No EGL devices enumerated")
        handles = (c.c_void_p * count.value)()
        if not query(len(handles), handles, c.byref(count)):
            raise RuntimeError("EGL device enumeration failed")
        return list(handles[: count.value])

    def identity(self, handle):
        query = self._proc("eglQueryDeviceStringEXT", c.c_char_p, c.c_void_p, c.c_int)
        extensions = (query(handle, _EGL_EXTENSIONS) or b"").split()
        identity = {}
        if b"EGL_EXT_device_persistent_id" in extensions:
            binary = self._proc(
                "eglQueryDeviceBinaryEXT",
                c.c_uint,
                c.c_void_p,
                c.c_int,
                c.c_int,
                c.c_void_p,
                c.POINTER(c.c_int),
            )
            buffer = c.create_string_buffer(16)
            size = c.c_int()
            if binary(handle, _EGL_UUID, 16, buffer, c.byref(size)) and size.value == 16:
                identity["uuid"] = str(uuid.UUID(bytes=buffer.raw))
        if b"EGL_NV_device_cuda" in extensions:
            attrib = self._proc(
                "eglQueryDeviceAttribEXT", c.c_uint, c.c_void_p, c.c_int, c.POINTER(c.c_ssize_t)
            )
            device = c.c_ssize_t()
            if attrib(handle, _EGL_CUDA, c.byref(device)):
                identity["cuda_device"] = device.value
        return identity

    def current(self):
        display = self.lib.eglGetCurrentDisplay()
        query = self._proc(
            "eglQueryDisplayAttribEXT", c.c_uint, c.c_void_p, c.c_int, c.POINTER(c.c_ssize_t)
        )
        device = c.c_ssize_t()
        if not display or not query(display, _EGL_DEVICE, c.byref(device)):
            raise RuntimeError("Cannot identify the current EGL display device")
        return device.value


def select_device(cuda, identities):
    """Prefer a physical UUID. Never replace a conflicting UUID with an ordinal."""
    matches = [i for i, info in enumerate(identities) if info.get("uuid") == cuda["uuid"]]
    if not matches:
        # Some NVIDIA stacks expose only the interoperable CUDA device handle.
        matches = [
            i
            for i, info in enumerate(identities)
            if "uuid" not in info and info.get("cuda_device") == cuda["cuda_device"]
        ]
    if len(matches) != 1:
        raise RuntimeError("Could not uniquely match the CUDA GPU to an EGL device")
    return matches[0]


def bind_gpu(target, report):
    if target == "spark" and platform.machine().lower() not in ("aarch64", "arm64"):
        raise RuntimeError("Spark qualification requires a native ARM64 host")
    if target == "athena" and not (
        os.environ.get("SLURM_JOB_ID") and os.environ.get("CUDA_VISIBLE_DEVICES")
    ):
        raise RuntimeError("Athena qualification requires a GPU-bound Slurm job")
    cuda = report["cuda"] = cuda_device()
    if target == "spark" and "gb10" not in cuda["name"].lower():
        raise RuntimeError("Spark qualification requires a GB10 GPU")
    egl = EGL()
    handles = egl.devices()
    identities = report["egl_devices"] = [egl.identity(handle) for handle in handles]
    index = report["device_index"] = select_device(cuda, identities)
    os.environ["NW_EGL_DEVICE_INDEX"] = str(index)
    return egl, handles[index]


def describe_window(window):
    window.MakeCurrent()
    if not window.IsCurrent() or window.GetClassName() != "vtkEGLRenderWindow":
        raise RuntimeError("Expected a current VTK EGL context")
    capabilities = dict(
        line.split(": ", 1) for line in window.ReportCapabilities().splitlines() if ": " in line
    )
    return {
        name: capabilities.get(key + " string", "").strip()
        for name, key in (
            ("egl_vendor", "EGL vendor"),
            ("gl_vendor", "OpenGL vendor"),
            ("renderer", "OpenGL renderer"),
            ("gl_version", "OpenGL version"),
        )
    }


def verify_window(info, binding):
    renderer = info["renderer"].lower()
    software = any(name in renderer for name in ("llvmpipe", "softpipe", "swrast", "swiftshader"))
    if binding is None:
        if not software:
            raise RuntimeError("Software baseline requires a recognized software renderer")
        return
    if (
        software
        or not renderer
        or "nvidia" not in info["gl_vendor"].lower()
        or "nvidia" not in info["egl_vendor"].lower()
    ):
        raise RuntimeError(f"Expected NVIDIA EGL and OpenGL, got {info}")
    egl, expected = binding
    if egl.current() != expected:
        raise RuntimeError("Live EGL display is not on the selected CUDA GPU")
