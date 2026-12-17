# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the local FPVS Studio Windows developer build."""

from __future__ import annotations

import sys
from pathlib import Path, PureWindowsPath

from PyInstaller.utils.hooks import (
    collect_data_files,
    collect_dynamic_libs,
    collect_submodules,
    copy_metadata,
)

repo_root = Path(SPECPATH).parents[1]
src_root = repo_root / "src"
entrypoint = src_root / "fpvs_studio" / "app" / "main.py"
app_icon = src_root / "fpvs_studio" / "assets" / "fpvs-studio.ico"


def _collect_submodules(package_name: str) -> list[str]:
    try:
        return collect_submodules(package_name)
    except Exception as error:
        raise RuntimeError(
            f"Could not collect PyInstaller submodules for {package_name}."
        ) from error


def _collect_data(package_name: str) -> list[tuple[str, str]]:
    try:
        return collect_data_files(package_name)
    except Exception as error:
        raise RuntimeError(
            f"Could not collect PyInstaller data files for {package_name}."
        ) from error


def _collect_binaries(package_name: str) -> list[tuple[str, str]]:
    try:
        return collect_dynamic_libs(package_name)
    except Exception as error:
        raise RuntimeError(
            f"Could not collect PyInstaller dynamic libraries for {package_name}."
        ) from error


def _copy_metadata(distribution_name: str) -> list[tuple[str, str]]:
    try:
        return copy_metadata(distribution_name)
    except Exception as error:
        raise RuntimeError(
            f"Could not copy PyInstaller package metadata for {distribution_name}."
        ) from error


def _is_host_icu_binary(binary: tuple[str, str, str]) -> bool:
    """Reject foreign ICU DLLs resolved from the release host's PATH.

    Qt6Core intentionally uses the unversioned ICU shim supplied by supported
    Windows versions. A third-party ``icuuc.dll`` discovered on PATH can export
    only version-suffixed symbols and make the frozen QtWidgets import fail.
    Its top-level ICU data DLL is unused once the foreign shim is removed.
    """

    destination = PureWindowsPath(binary[0])
    if len(destination.parts) != 1:
        return False
    name = destination.name.lower()
    return name == "icuuc.dll" or (name.startswith("icudt") and name.endswith(".dll"))


hiddenimports = _collect_submodules("fpvs_studio")
hiddenimports += _collect_submodules("serial")
hiddenimports += _collect_submodules("psychopy.visual")
if sys.platform.startswith("linux"):
    # Library credentials deliberately select Secret Service instead of backend discovery.
    hiddenimports += ["keyring.backends.SecretService", "secretstorage"]
hiddenimports += [
    "psychopy",
    "psychopy.core",
    "psychopy.visual",
    "psychopy.visual.backends",
    "psychopy.visual.backends.glfwbackend",
    "psychopy.visual.line",
    "psychopy.visual.backends.pygletbackend",
    "psychopy.hardware",
    "psychopy.hardware.keyboard",
    "psychtoolbox",
    "pyglet",
    "sounddevice",
]

datas = []
for package in (
    "fpvs_studio",
    "psychopy",
    "psychtoolbox",
    "pyglet",
):
    datas += _collect_data(package)

for distribution in (
    "fpvs-studio",
    "psychopy",
    "psychtoolbox",
    "pyglet",
    "pyserial",
    "sounddevice",
    "Pillow",
    "numpy",
    "PySide6",
    "pydantic",
):
    datas += _copy_metadata(distribution)

if sys.platform.startswith("linux"):
    datas += _copy_metadata("keyring")
    datas += _copy_metadata("SecretStorage")

binaries = []
for package in (
    "psychopy",
    "psychtoolbox",
    "sounddevice",
):
    binaries += _collect_binaries(package)

excludedimports = [
    "PyQt5",
    "PyQt6",
    "PySide2",
    "tkinter",
    "_tkinter",
    "PIL.ImageTk",
    "PIL._imagingtk",
]
if sys.platform == "win32":
    # Preserve the published Windows runtime's OpenMP policy. This optional
    # diagnostic/controller module changes KMP_DUPLICATE_LIB_OK on import.
    # NumPy and SciPy support its absence; Studio does not use its APIs.
    excludedimports.append("threadpoolctl")

a = Analysis(
    [str(entrypoint)],
    pathex=[str(src_root)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    # PsychoPy's monitor tools use WXAgg. Automatic discovery also picks up
    # the TkAgg backend used by ImageIO's standalone TIFF viewer.
    hooksconfig={"matplotlib": {"backends": "WXAgg"}},
    runtime_hooks=(
        [str(Path(SPECPATH) / "studio_preview.py")] if "--studio-preview" in sys.argv[1:] else []
    ),
    excludes=excludedimports,
    noarchive=False,
)
a.binaries = [binary for binary in a.binaries if not _is_host_icu_binary(binary)]
if sys.platform == "win32":
    # PyInstaller's PsychoPy hook also collects these Builder application examples.
    a.datas = [
        data for data in a.datas
        if not PureWindowsPath(data[0]).is_relative_to("psychopy/demos/builder")
    ]
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="FPVS Studio",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(app_icon),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="FPVS Studio",
)
