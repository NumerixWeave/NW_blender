# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""GPU qualification must fail closed even on a functioning Mesa host."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from nw_render import gpu

ROOT = Path(__file__).resolve().parents[1]
CUDA = {"uuid": "selected", "cuda_device": 0, "name": "NVIDIA GB10"}
NVIDIA = {"renderer": "NVIDIA GB10", "gl_vendor": "NVIDIA", "egl_vendor": "NVIDIA"}


class QualificationTests(unittest.TestCase):
    def test_remapped_device_selects_uuid_and_preserves_slurm_binding(self):
        egl = Mock()
        egl.devices.return_value = [501, 502, 503]
        egl.identity.side_effect = [{}, {"uuid": "other", "cuda_device": 0}, CUDA]
        with (
            patch.dict(os.environ, SLURM_JOB_ID="17", CUDA_VISIBLE_DEVICES="5"),
            patch.object(gpu, "cuda_device", return_value=CUDA),
            patch.object(gpu, "EGL", return_value=egl),
        ):
            report = {}
            self.assertEqual(gpu.bind_gpu("athena", report), (egl, 503))
            self.assertEqual(os.environ["NW_EGL_DEVICE_INDEX"], "2")
            self.assertEqual(os.environ["CUDA_VISIBLE_DEVICES"], "5")
            self.assertEqual(report["device_index"], 2)

    def test_missing_ambiguous_and_conflicting_identifiers(self):
        handle = {"cuda_device": 0}
        self.assertEqual(gpu.select_device(CUDA, [{}, handle]), 1)
        for devices in ([], [CUDA, CUDA], [handle, handle], [dict(handle, uuid="other")]):
            with self.subTest(devices=devices), self.assertRaises(RuntimeError):
                gpu.select_device(CUDA, devices)

    def test_live_vendor_and_display(self):
        egl = Mock()
        egl.current.return_value = 502
        gpu.verify_window(NVIDIA, (egl, 502))
        with self.assertRaisesRegex(RuntimeError, "selected CUDA GPU"):
            gpu.verify_window(NVIDIA, (egl, 500))
        for change in (
            dict(gl_vendor="Mesa"),
            dict(egl_vendor="Mesa"),
            dict(renderer="llvmpipe"),
            dict(renderer=""),
        ):
            with self.subTest(change=change), self.assertRaisesRegex(RuntimeError, "NVIDIA"):
                gpu.verify_window(dict(NVIDIA, **change), (egl, 502))
        with self.assertRaises(RuntimeError):
            gpu.verify_window(NVIDIA, None)
        gpu.verify_window(dict(NVIDIA, renderer="llvmpipe"), None)

    def test_spark_needs_arm_and_gb10(self):
        with (
            patch.object(gpu.platform, "machine", return_value="x86_64"),
            self.assertRaisesRegex(RuntimeError, "ARM64"),
        ):
            gpu.bind_gpu("spark", {})
        with (
            patch.object(gpu.platform, "machine", return_value="aarch64"),
            patch.object(gpu, "cuda_device", return_value=dict(CUDA, name="A100")),
            self.assertRaisesRegex(RuntimeError, "GB10"),
        ):
            gpu.bind_gpu("spark", {})

    def test_failed_qualification_and_refusal_to_replace_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "results"
            env = dict(os.environ, SLURM_JOB_ID="", CUDA_VISIBLE_DEVICES="")
            command = [
                sys.executable,
                "tools/qualify_gpu.py",
                "--target",
                "athena",
                "--output",
                str(output),
            ]
            result = subprocess.run(command, env=env, cwd=ROOT, capture_output=True)
            self.assertEqual(result.returncode, 1, result.stderr)
            path = output / "report.json"
            raw = path.read_bytes()
            report = json.loads(raw)
            self.assertEqual(report["status"], "FAILED")
            self.assertIn("Slurm", report["error"])
            self.assertEqual(
                subprocess.run(command, env=env, cwd=ROOT, capture_output=True).returncode, 2
            )
            self.assertEqual(path.read_bytes(), raw)
