# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Moving masked CELL volumes, from the PVD worker through the PNG sequence."""

import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import vtk

if __package__:
    from .test_render_cli import OFFSCREEN, command, pixels
else:
    from test_render_cli import OFFSCREEN, command, pixels


def moving_tetra(root):
    top = ET.Element("VTKFile", type="Collection")
    collection = ET.SubElement(top, "Collection")
    for i, (time, value) in enumerate(((0, 0), (0.15, 1), (0.5, 3))):
        # Translate by one box per snapshot. Rotate the middle tetrahedron
        # by 180 degrees about z so reusing the first mask is also detectable.
        points = vtk.vtkPoints()
        for x, y, z in ((0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)):
            if i == 1:
                x, y = 1 - x, 1 - y
            points.InsertNextPoint(i + x, y, z)
        mesh = vtk.vtkUnstructuredGrid()
        mesh.SetPoints(points)
        mesh.InsertNextCell(vtk.VTK_TETRA, 4, (0, 1, 2, 3))
        levels = vtk.vtkDoubleArray()
        levels.SetName("level")
        levels.InsertNextValue(value)
        mesh.GetCellData().AddArray(levels)
        path = root / f"sample{i}.vtu"
        writer = vtk.vtkXMLUnstructuredGridWriter()
        writer.SetInputData(mesh)
        writer.SetFileName(str(path))
        if not writer.Write():
            raise OSError(f"Could not write {path}")
        ET.SubElement(collection, "DataSet", timestep=str(time), file=path.name)
    series = root / "moving.pvd"
    ET.ElementTree(top).write(series)
    return series


class VolumeSeries(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cache = self.root / "cache"
        command(
            "prepare_cache.py",
            moving_tetra(self.root),
            "--output",
            self.cache,
            "--mode",
            "volume",
            "--field",
            "level",
            "--association",
            "CELL",
            "--resample-vtu",
            "--volume-resolution",
            "16",
            "12",
            "8",
            "--time-step",
            "0.1",
        )

    def test_validate_detects_missing_mask_in_last_snapshot(self):
        args = ("-m", "nw_render", "validate", self.cache, "--all-frames")
        self.assertEqual(command(*args)["validated_frames"], 3)
        last = self.cache / "frame_000002.npz"
        with np.load(last) as archive:
            data = {key: archive[key] for key in archive.files if key != "mask"}
        np.savez(last, **data)
        error = command(*args, success=False)
        self.assertIn("frame 2", error)
        self.assertIn("mask", error)

    @unittest.skipUnless(OFFSCREEN, "Set NW_TEST_OFFSCREEN=1 with a working OpenGL context")
    def test_masked_motion_and_physical_holds(self):
        spec = self.root / "view.json"
        spec.write_text(
            json.dumps(
                dict(
                    width=300,
                    height=100,
                    view="+z",
                    background=[0, 0, 0],
                    volume_opacity=[1, 1],
                    caption=False,
                    legend=False,
                )
            ),
            encoding="utf-8",
        )
        output = self.root / "frames"
        args = ("-m", "nw_render", "animate", self.cache)
        result = command(*args, "--output", output, "--spec", spec, "--fps", "12")
        self.assertEqual(result["range"], [0, 3])
        self.assertEqual(result["fps"], 12)
        self.assertEqual(result["frame_count"], 6)
        self.assertEqual(len(list(output.glob("*.png"))), 6)
        timeline = json.loads((output / "timeline.json").read_text(encoding="utf-8"))
        self.assertEqual(
            [(f["time"], f["first_frame"], f["hold"]) for f in timeline["frames"]],
            [(0, 1, 2), (0.15, 3, 3), (0.5, 6, 1)],
        )
        # With the sequence bounds [0,3] x [0,1], the three boxes project
        # to 90 pixels each. Probe opposite corners inside every box. Only
        # one ray hits the tetrahedron, even when its physical value is zero.
        rows = [27, 72, 27, 72, 27, 72]
        cols = [37, 82, 127, 172, 217, 262]
        expected = np.zeros((3, 6, 3), dtype=int)
        expected[0, 0] = [13, 20, 115]
        expected[1, 3] = [13, 140, 191]
        expected[2, 4] = [255, 230, 20]
        # At dt=0.1 the saved t=0.15 first appears at t=0.2, never earlier.
        for number, source in enumerate((0, 0, 1, 1, 1, 2), start=1):
            with self.subTest(number=number):
                image = pixels(output / f"frame_{number:06d}.png")
                self.assertEqual(image.shape, (100, 300, 3))
                np.testing.assert_allclose(image[rows, cols], expected[source], atol=3)
