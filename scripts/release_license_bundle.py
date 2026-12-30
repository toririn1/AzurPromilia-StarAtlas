"""Collect exact installed Python package notices before freezing distribution provenance.

This is a notice inventory, not complete corresponding source or asset permission.
"""
from __future__ import annotations
import hashlib
from importlib import metadata
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import sys

BUNDLE_NAME = "THIRD_PARTY_LICENSES"
EXTRA_DISTS = ("pyinstaller", "setuptools")


def collect_runtime_notices(root: Path, stage: Path) -> dict:
    root, stage = Path(root), Path(stage)
    output = stage / BUNDLE_NAME
    output.mkdir(exist_ok=False)
    lock = (root / "requirements-windows-py312.lock.txt").read_text(encoding="utf-8-sig")
    pins = re.findall(r"^([\w.-]+)==([^\s]+)", lock, re.MULTILINE)
    if not pins:
        raise ValueError("Missing runtime dependency lock")
    packages = []
    for name, expected in [*pins, *((name, None) for name in EXTRA_DISTS)]:
        dist = metadata.distribution(name)
        if expected is not None and dist.version != expected:
            raise ValueError(f"Runtime dependency mismatch: {name}")
        folder = output / f"{name}-{dist.version}"
        files = []
        for entry in dist.files or ():
            parts = PurePosixPath(str(entry).replace("\\", "/")).parts
            if not any(part.lower().endswith(".dist-info") for part in parts):
                continue
            if not (any(part.lower() == "licenses" for part in parts) or
                    re.match(r"^(license|copying|notice|copyright)", parts[-1], re.IGNORECASE)):
                continue
            # Keep the entire distribution-relative path: setuptools includes
            # multiple vendored dist-info directories with distinct LICENSE files.
            rel = PurePosixPath(*parts)
            if rel.is_absolute() or ".." in rel.parts or not rel.parts:
                raise ValueError("Invalid license file path")
            src = Path(dist.locate_file(entry))
            if not src.is_file():
                continue
            dst = folder.joinpath(*rel.parts)
            dst.parent.mkdir(parents=True, exist_ok=True)
            if dst.exists():
                raise ValueError("Duplicate license file path")
            shutil.copyfile(src, dst)
            files.append({"path": dst.relative_to(output).as_posix(), "sha256": hashlib.sha256(dst.read_bytes()).hexdigest()})
        if not files:
            raise ValueError(f"Missing license notice for {name}")
        packages.append({"name": name, "version": dist.version,
                         "license": dist.metadata.get("License-Expression") or dist.metadata.get("License"),
                         "notices": files})
    python_license = next((Path(sys.base_prefix) / n for n in ("LICENSE.txt", "LICENSE", "LICENSE.rst") if (Path(sys.base_prefix) / n).is_file()), None)
    if python_license is None:
        raise ValueError("Python runtime license not found")
    py_dir = output / "Python"
    py_dir.mkdir()
    shutil.copyfile(python_license, py_dir / "LICENSE.txt")
    report = {"python": ".".join(map(str, sys.version_info[:3])), "packages": packages,
              "status": "notice_inventory_only_not_redistribution_clearance",
              "python_license_sha256": hashlib.sha256((py_dir / "LICENSE.txt").read_bytes()).hexdigest(),
              "remaining": ["Embedded native runtime components and corresponding source obligations", "Game derived maps, images and community data rights"]}
    (output / "INVENTORY.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"runtime_notice_packages": len(packages), "runtime_notice_file_records": sum(len(p["notices"]) for p in packages), "runtime_notice_inventory_sha256": hashlib.sha256((output / "INVENTORY.json").read_bytes()).hexdigest()}
