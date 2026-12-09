"""Charge le pont Cairo de PyGObject, indispensable pour dessiner."""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def ensure_cairo_bridge() -> None:
    import gi

    if not _bridge_present():
        vendor = _vendor_dir()
        if not any(vendor.glob("_gi_cairo*.so")):
            _download_bridge(vendor)
        if any(vendor.glob("_gi_cairo*.so")) and str(vendor) not in gi.__path__:
            gi.__path__.append(str(vendor))
    if not _bridge_present():
        sys.stderr.write(
            "Impossible de dessiner la fenêtre : python3-gi-cairo est absent.\n"
            "Installez-le avec : sudo apt install python3-gi-cairo\n"
        )
        raise SystemExit(1)
    gi.require_foreign("cairo")


def _bridge_present() -> bool:
    try:
        import gi._gi_cairo  # noqa: F401
    except ImportError:
        return False
    return True


def _vendor_dir() -> Path:
    return Path(__file__).resolve().parent.parent / ".vendor" / "gi"


def _download_bridge(vendor: Path) -> None:
    vendor.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(
                ["apt-get", "download", "python3-gi-cairo"],
                cwd=tmp,
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            debs = list(Path(tmp).glob("python3-gi-cairo_*.deb"))
            if not debs:
                return
            extract = Path(tmp) / "extract"
            subprocess.run(
                ["dpkg-deb", "-x", str(debs[0]), str(extract)],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            source = extract / "usr/lib/python3/dist-packages/gi"
            for library in source.glob("_gi_cairo*.so"):
                shutil.copy(library, vendor / library.name)
    except (OSError, subprocess.CalledProcessError):
        return
