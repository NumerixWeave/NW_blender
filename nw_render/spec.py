# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Renderer-independent, versioned frame settings and scalar colors."""

import math
from collections.abc import Mapping
from dataclasses import asdict, dataclass, fields

import numpy as np

_VIEWS = ("iso", "+x", "-x", "+y", "-y", "+z", "-z")
_PALETTES = ("nw", "gray")
# Keep in sync with the add-on's palette(), without importing Blender.
_RAMP = np.array([[0.05, 0.08, 0.45], [0.05, 0.55, 0.75], [0.45, 0.8, 0.42], [1.0, 0.9, 0.08]])
_Triple = tuple[float, float, float]


def _number(name, value):
    if type(value) in (int, float):
        try:
            if math.isfinite(value):
                return float(value)
        except OverflowError:
            pass
    raise ValueError(f"{name} must be a finite number")


def _vector(name, value, size=3):
    if not isinstance(value, (list, tuple)) or len(value) != size:
        raise ValueError(f"{name} must contain {size} numbers")
    return tuple(_number(name, v) for v in value)


def _limits(value):
    lo, hi = _vector("scalar_range", value, 2)
    if lo > hi:
        raise ValueError("scalar_range minimum exceeds maximum")
    return lo, hi


def _check_keys(cls, data):
    if not isinstance(data, Mapping):
        raise ValueError(f"{cls.__name__} must be an object")
    allowed = {field.name for field in fields(cls)}
    for key in data:
        if key not in allowed:
            raise ValueError(f"Unknown {cls.__name__} key {key!r}")


@dataclass(frozen=True, slots=True)
class Camera:
    """Parallel projection in data coordinates. Scale is half the visible height."""

    position: _Triple
    target: _Triple
    up: _Triple
    parallel_scale: float

    def __post_init__(self):
        for name in ("position", "target", "up"):
            object.__setattr__(self, name, _vector(name, getattr(self, name)))
        scale = _number("parallel_scale", self.parallel_scale)
        if scale <= 0:
            raise ValueError("parallel_scale must be positive")
        object.__setattr__(self, "parallel_scale", scale)

        direction = tuple(t - p for p, t in zip(self.position, self.target))
        distance = math.hypot(*direction)
        up_length = math.hypot(*self.up)
        if not 0 < distance < math.inf:
            raise ValueError("camera position and target must have finite, nonzero separation")
        if not 0 < up_length < math.inf:
            raise ValueError("camera up must have finite, nonzero length")
        normal = np.cross(np.array(direction) / distance, np.array(self.up) / up_length)
        if np.linalg.norm(normal) < 1e-12:
            raise ValueError("camera up cannot be parallel to the viewing direction")


@dataclass(frozen=True, slots=True)
class RenderSpec:
    """Settings for one saved frame. A custom camera replaces the named view."""

    schema_version: int = 1
    width: int = 1280
    height: int = 720
    frame: int = 0
    background: _Triple = (0.08, 0.09, 0.11)
    legend: bool = True
    caption: bool = True
    view: str | None = None
    camera: Camera | None = None
    palette: str = "nw"
    scalar_range: tuple[float, float] | None = None
    volume_opacity: tuple[float, float] = (0.05, 0.35)
    volume_unit_distance: float | None = None

    def __post_init__(self):
        if type(self.schema_version) is not int or self.schema_version != 1:
            raise ValueError("RenderSpec requires schema_version 1")
        for name in ("width", "height"):
            value = getattr(self, name)
            if type(value) is not int or not 1 <= value <= 8192:
                raise ValueError(f"{name} must be an integer in [1, 8192]")
        if self.width * self.height > 33_554_432:
            raise ValueError("image exceeds 33,554,432 pixels")
        if type(self.frame) is not int or self.frame < 0:
            raise ValueError("frame must be a nonnegative integer")
        if type(self.legend) is not bool or type(self.caption) is not bool:
            raise ValueError("legend and caption must be booleans")
        background = _vector("background", self.background)
        if not all(0 <= v <= 1 for v in background):
            raise ValueError("background RGB components must be in [0, 1]")
        object.__setattr__(self, "background", background)
        opacity = _vector("volume_opacity", self.volume_opacity, 2)
        if not all(0 <= v <= 1 for v in opacity):
            raise ValueError("volume_opacity endpoints must be in [0, 1]")
        object.__setattr__(self, "volume_opacity", opacity)
        if self.volume_unit_distance is not None:
            distance = _number("volume_unit_distance", self.volume_unit_distance)
            if distance <= 0:
                raise ValueError("volume_unit_distance must be positive")
            object.__setattr__(self, "volume_unit_distance", distance)
        if self.scalar_range is not None:
            object.__setattr__(self, "scalar_range", _limits(self.scalar_range))
        if type(self.palette) is not str or self.palette not in _PALETTES:
            raise ValueError(f"palette must be one of {_PALETTES}")
        if self.camera is not None:
            if not isinstance(self.camera, Camera):
                raise ValueError("camera must be a Camera")
            if self.view is not None:
                raise ValueError("choose either view or camera")
        elif self.view is None:
            object.__setattr__(self, "view", "iso")
        elif type(self.view) is not str or self.view not in _VIEWS:
            raise ValueError(f"view must be one of {_VIEWS}")

    @classmethod
    def from_dict(cls, data: Mapping) -> "RenderSpec":
        """Load a JSON object. Missing settings use the v1 defaults."""
        _check_keys(cls, data)
        kwargs = dict(data)
        if "view" in kwargs and kwargs["view"] is None:
            raise ValueError("view must be a named view")
        camera = kwargs.get("camera")
        if camera is not None:
            _check_keys(Camera, camera)
            for field in fields(Camera):
                if field.name not in camera:
                    raise ValueError(f"camera requires {field.name}")
            kwargs["camera"] = Camera(**camera)
        return cls(**kwargs)

    def to_dict(self) -> dict:
        """Return a detached JSON object with all effective settings."""
        data = asdict(self)
        data["background"] = list(self.background)
        data["volume_opacity"] = list(self.volume_opacity)
        if self.scalar_range is not None:
            data["scalar_range"] = list(self.scalar_range)
        if self.camera is not None:
            del data["view"]
            for name in ("position", "target", "up"):
                data["camera"][name] = list(data["camera"][name])
        return data


def normalized(values, limits):
    """Clip to the display range and map to [0, 1]. Constant fields use zero."""
    lo, hi = _limits(limits)
    values = np.asarray(values, dtype=float)
    finite = np.isfinite(values)
    t = np.zeros_like(values)
    if hi > lo:
        clipped = np.clip(np.where(finite, values, lo), lo, hi)
        if math.isfinite(hi - lo):
            t = (clipped - lo) / (hi - lo)
        else:
            # Opposite-sign finite endpoints may overflow when subtracted.
            t = (clipped / 2 - lo / 2) / (hi / 2 - lo / 2)
    return t


def colors(values, limits, palette="nw"):
    """Map scalars to uint8 RGB, with magenta for NaN and infinities."""
    if type(palette) is not str or palette not in _PALETTES:
        raise ValueError(f"palette must be one of {_PALETTES}")
    t = normalized(values, limits)
    if palette == "gray":
        rgb = np.repeat(t[..., None], 3, axis=-1)
    else:
        t = t * 3
        i = np.minimum(t.astype(int), 2)
        weight = (t - i)[..., None]
        rgb = _RAMP[i] * (1 - weight) + _RAMP[i + 1] * weight
    result = np.rint(rgb * 255).astype(np.uint8)
    result[~np.isfinite(values)] = (255, 0, 255)
    return result
