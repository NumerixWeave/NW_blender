# Copyright (c) 2026, Shmuel Osovski
# SPDX-License-Identifier: GPL-3.0-or-later

"""Package the installable legacy add-on without private paths or generated files."""

import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

# Review changes to the installable package explicitly. The worker runs externally.
FILES = (
    "__init__.py",
    "layer_scene.py",
    "layer_worker.py",
    "presentation.py",
    "requirements-worker.txt",
    "volume.py",
    "worker.py",
)


def build(output):
    root = Path(__file__).resolve().parents[1]
    folder = root / "numerixweave_viz"
    inputs = {name: folder / name for name in FILES}
    inputs.update({name: root / name for name in ("LICENSE", "NOTICE.md")})
    if folder.is_symlink() or any(
        path.is_symlink() or not path.is_file() for path in inputs.values()
    ):
        raise ValueError("Missing or linked add-on source, license or notice")
    with ZipFile(output, "x", compression=ZIP_DEFLATED) as archive:
        for name, path in inputs.items():
            entry = ZipInfo(f"numerixweave_viz/{name}")  # stable timestamp
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, path.read_bytes(), compress_type=ZIP_DEFLATED)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New ZIP path (never overwritten)")
    build(parser.parse_args().output)
