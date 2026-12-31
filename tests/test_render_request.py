# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Checks of a preset render request, without Blender."""

import json
import os
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from nw_render import Camera
from render_preset import PREFIX, LayerCut, PerspectiveCamera, RenderRequest, stop_on_sigterm

_FOLDER = Path(tempfile.gettempdir()).resolve()
_BASE = dict(
    schema_version=1,
    cache=str(_FOLDER / "cache"),
    preset="overview",
    width=960,
    height=720,
    output=str(_FOLDER / "out"),
    first=1,
    last=3,
)
_VIEW = dict(position=[0, 0, 3], target=[0, 0, 0], up=[0, 1, 0])
_CUT = dict(axis="y", at=0.5, keep="below")
_RAMP = [[0, 0, 0, 0], [0.25, 1, 0, 0], [1, 1, 1, 1]]


class RenderRequestTests(unittest.TestCase):
    def test_required_keys_alone_keep_the_preset(self):
        request = RenderRequest.from_dict(_BASE)
        self.assertEqual((request.kind, request.cache), ("overview", _FOLDER / "cache"))
        optional = ("camera", "colors", "background", "title", "exposure", "video", "fps", "cut")
        for name in (*optional, "light", "line_width", "line_color", "legend"):
            self.assertIsNone(getattr(request, name))
        for name in _BASE:
            data = {k: v for k, v in _BASE.items() if k != name}
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, f"requires {name}"):
                RenderRequest.from_dict(data)

    def test_all_optional_keys(self):
        data = _BASE | dict(
            preset="custom",
            kind="overview",
            camera=_VIEW | dict(view_angle=30),
            scalar_range=[-1, 2],
            colors=_RAMP,
            missing_color=[0.5, 0.5, 0.5],
            background=[1, 1, 1],
            title="Spannung σ",
            exposure=-1,
            light=0.5,
            line_width=1.5,
            line_color=[0, 0, 0.5],
            legend="below",
            video=True,
            fps=12,
        )
        request = RenderRequest.from_dict(json.loads(json.dumps(data)))
        self.assertEqual(request.camera, PerspectiveCamera(**_VIEW, view_angle=30))
        self.assertEqual(request.colors, tuple(map(tuple, _RAMP)))
        self.assertEqual((request.scalar_range, request.fps), ((-1, 2), 12))
        self.assertEqual((request.light, request.line_width), (0.5, 1.5))
        self.assertEqual((request.line_color, request.legend), ((0, 0, 0.5), "below"))
        request = RenderRequest.from_dict(_BASE | dict(camera=_VIEW | dict(parallel_scale=2)))
        self.assertEqual(request.camera, Camera(**_VIEW, parallel_scale=2))
        request = RenderRequest.from_dict(
            _BASE | dict(preset="layers", palette="alternate", direction="top", title=None)
        )
        self.assertEqual((request.kind, request.palette), ("layers", "alternate"))
        cut = dict(axis="x", at=2, keep="above")
        request = RenderRequest.from_dict(_BASE | dict(preset="layers", cut=cut))
        self.assertEqual(request.cut, LayerCut("x", 2.0, "above"))
        request = RenderRequest.from_dict(_BASE | dict(preset="layers", cut="none"))
        self.assertEqual(request.cut, "none")

    def test_bad_values_name_their_key(self):
        for changes, text in (
            (dict(zoom=1), "Unknown RenderRequest key 'zoom'"),
            (dict(schema_version=2), "schema_version 1"),
            (dict(schema_version=True), "schema_version 1"),
            (dict(cache="cache"), "cache must be an absolute path"),
            (dict(cache=None), "cache must be an absolute path"),
            (dict(output=3), "output must be an absolute path"),
            (dict(output="//out"), "output must be a"),
            (dict(output="/a\0b"), "output must be an absolute path"),
            (dict(preset="fancy"), "preset must be one of"),
            (dict(preset=["overview"]), "preset must be one of"),
            (dict(preset="custom"), "kind must be one of"),
            (dict(kind="layers"), "kind applies only"),
            (dict(width=15), "width must be an integer"),
            (dict(height=720.0), "height must be an integer"),
            (dict(width=8192, height=8192), "pixels"),
            (dict(first=0), "first must be an integer"),
            (dict(last=True), "last must be an integer"),
            (dict(first=4), "first must not exceed last"),
            (dict(camera=[]), "camera must be an object"),
            (dict(camera=_VIEW), "either parallel_scale or view_angle"),
            (dict(camera=_VIEW | dict(parallel_scale=1, view_angle=30)), "either parallel_scale"),
            (dict(camera=dict(view_angle=30)), "camera requires position"),
            (dict(camera=_VIEW | dict(view_angle=30, roll=1)), "key 'roll'"),
            (dict(camera=_VIEW | dict(view_angle=180)), "view_angle must be in"),
            (dict(camera=_VIEW | dict(view_angle=30, up=[0, 0, 1])), "up cannot be parallel"),
            (dict(camera=_VIEW | dict(parallel_scale=0)), "parallel_scale must be positive"),
            (dict(camera=_VIEW | dict(view_angle=30), direction="top"), "direction or camera"),
            (dict(direction="left"), "direction must be one of"),
            (dict(scalar_range=[1, 0]), "scalar_range"),
            (dict(scalar_range=[0, float("nan")]), "scalar_range"),
            (dict(colors=_RAMP[:1]), "colors must be a list"),
            (dict(colors=_RAMP[1:]), "colors places"),
            (dict(colors=[_RAMP[0], _RAMP[0], _RAMP[2]]), "colors places"),
            (dict(colors=[_RAMP[0], [1, 1, 1]]), "colors must contain 4 numbers"),
            (dict(colors=[_RAMP[0], [1, 0, 0, 255]]), "colors RGB"),
            (dict(colors=_RAMP, palette="standard"), "palette or colors"),
            (dict(palette="nw"), "palette must be one of"),
            (dict(missing_color=[0, 0]), "missing_color"),
            (dict(background=[0, 0, 2]), "background RGB"),
            (dict(title=""), "title must be"),
            (dict(title="a\nb"), "title must be"),
            (dict(title="a" * 101), "title must be"),
            (dict(exposure=9), "exposure must be in"),
            (dict(exposure="1"), "exposure must be a finite number"),
            (dict(light=1.1), "light must be in"),
            (dict(light=-0.1), "light must be in"),
            (dict(light=True), "light must be a finite number"),
            (dict(line_width=21), "line_width must be in"),
            (dict(line_width="1"), "line_width must be a finite number"),
            (dict(line_color=[0, 0, 0]), "line_color applies only"),
            (dict(line_color=[0, 0, 0], line_width=0), "line_color applies only"),
            (dict(line_color=[0, 0, 2], line_width=1), "line_color RGB"),
            (dict(legend="beside"), "legend must be one of"),
            (dict(video=1), "video must be a boolean"),
            (dict(video=True, width=961), "even width and height"),
            (dict(fps=24), "fps applies only"),
            (dict(video=True, fps=0), "fps must be an integer"),
            (dict(preset="layers", colors=_RAMP), "colors applies only"),
            (dict(preset="layers", scalar_range=[0, 1]), "scalar_range applies only"),
            (dict(preset="layers", light=0.5), "light applies only"),
            (dict(preset="layers", line_width=1), "line_width applies only"),
            (dict(preset="layers", legend="below"), "legend applies only"),
            (dict(cut=_CUT), "cut applies only to layers"),
            (dict(preset="layers", cut="half"), 'cut must be an object or "none"'),
            (dict(preset="layers", cut=dict(axis="x", at=1)), "cut requires keep"),
            (dict(preset="layers", cut=_CUT | dict(axis="X")), "cut axis must be one of"),
            (dict(preset="layers", cut=_CUT | dict(at=float("inf"))), "cut at must be a finite"),
            (dict(preset="layers", cut=_CUT | dict(keep="left")), "cut keep must be one of"),
            (dict(preset="layers", cut=_CUT | dict(tilt=1)), "Unknown LayerCut key 'tilt'"),
        ):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, text):
                RenderRequest.from_dict(_BASE | changes)
        with self.assertRaisesRegex(ValueError, "must be an object"):
            RenderRequest.from_dict([])

    def test_windows_runs_without_the_stop_signal(self):
        # Python has no os.set_blocking on Windows before version 3.12.
        before = signal.getsignal(signal.SIGTERM)
        with mock.patch.object(sys, "platform", "win32"), mock.patch.object(os, "set_blocking"):
            del os.set_blocking
            stop_on_sigterm(_FOLDER / "staging", _FOLDER / "blender")
        self.assertIs(signal.getsignal(signal.SIGTERM), before)

    def test_failure_is_one_message_and_a_failed_exit(self):
        # Outside Blender the script cannot draw, which is a failure like any other.
        result = subprocess.run(
            [sys.executable, "-B", str(root / "render_preset.py")], capture_output=True, text=True
        )
        lines = [line for line in result.stdout.splitlines() if line.startswith(PREFIX)]
        self.assertEqual((result.returncode, len(lines)), (1, 1))
        self.assertEqual(json.loads(lines[0][len(PREFIX) :])["event"], "error")
