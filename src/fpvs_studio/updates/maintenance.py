"""Per-user Windows maintenance. The UI can request a review, never an unattended removal."""

from __future__ import annotations

import hashlib
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from threading import Event

from fpvs_studio import APP_NAME, IS_PREVIEW, __version__
from fpvs_studio.updates import helper_runtime as runtime
from fpvs_studio.updates.cache_io import check_cancel, guarded_read_path, locked_cache
from fpvs_studio.updates.models import UpdateError
from fpvs_studio.updates.process_launch import launch_independent_process

ACTIONS = ("repair", "uninstall", "reset")
_BUSY = (
    "Close all windows of this installation before continuing. Finish any active experiment first."
)
_CHANGED = "The installation changed. Close Maintenance and reopen it from the Start menu."
_REINSTALL = "Run the original full installer again, or use Windows Settings > Apps to uninstall."


@dataclass(frozen=True)
class MaintenanceInfo:
    installation: runtime.InstalledApplication
    size_kib: int | None
    uninstaller: Path | None
    uninstaller_hash: str
    setup: Path | None = None
    setup_hash: str = ""


def _digest(value: object) -> str:
    return (
        value.lower() if isinstance(value, str) and re.fullmatch("[0-9a-fA-F]{64}", value) else ""
    )


def _details() -> dict[str, object]:
    import winreg

    values: dict[str, object] = {}
    with winreg.OpenKey(
        winreg.HKEY_CURRENT_USER,
        runtime._UNINSTALL_KEY,
        0,
        winreg.KEY_READ | winreg.KEY_WOW64_64KEY,
    ) as key:
        for name in (
            "EstimatedSize",
            "UninstallString",
            "StudioUninstallSHA256",
            "StudioSetupPath",
            "StudioSetupSHA256",
            "DisplayName",
            "InstallLocation",
        ):
            try:
                value, kind = winreg.QueryValueEx(key, name)
            except FileNotFoundError:
                continue
            if kind == (winreg.REG_DWORD if name == "EstimatedSize" else winreg.REG_SZ):
                values[name] = value
    return values


def _target() -> runtime.InstalledApplication:
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        raise UpdateError("Maintenance is available in the installed Windows version of Studio.")
    target = runtime.registered_installation()
    if target is None or target.version != __version__:
        raise UpdateError(_CHANGED)
    if IS_PREVIEW and target.root != runtime.helper_cache_dir().parents[1] / "Programs" / APP_NAME:
        raise UpdateError("Preview requires its own installation folder.")
    if (target.root / "project.json").exists() or (target.root / ".fpvs-studio").exists():
        raise UpdateError("This installation contains project data. Move your projects first.")
    return target


def inspect_installation() -> MaintenanceInfo:
    """Read only this build's registration. Never treat the registry as a command line."""
    target = _target()
    values = _details()
    if (
        values.get("DisplayName") != f"{APP_NAME} {target.version}"
        or Path(str(values.get("InstallLocation", ""))) != target.root
    ):
        raise UpdateError(_CHANGED)
    command = str(values.get("UninstallString", ""))
    if command.startswith('"') and command.endswith('"'):
        command = command[1:-1]
    candidate = Path(command)
    uninstaller = (
        candidate
        if candidate.parent == target.root
        and re.fullmatch(r"unins[0-9]{3}\.exe", candidate.name, re.IGNORECASE)
        else None
    )
    size = values.get("EstimatedSize")
    setup_path = Path(str(values.get("StudioSetupPath", "")))
    return MaintenanceInfo(
        target,
        size if isinstance(size, int) and size > 0 else None,
        uninstaller,
        _digest(values.get("StudioUninstallSHA256")),
        setup_path if IS_PREVIEW and setup_path.is_absolute() else None,
        _digest(values.get("StudioSetupSHA256")) if IS_PREVIEW else "",
    )


def open_review(action: str, cancel: Event) -> None:
    """Staging is cancellable and only opens a review. No command-line switch accepts it."""
    if action not in ACTIONS:
        raise UpdateError("Unknown maintenance option.")
    target = _target()
    if Path(sys.executable) != target.root / runtime.STUDIO_FILENAME:
        raise UpdateError(_CHANGED)
    check_cancel(cancel)
    command = runtime.helper_command("--review", action)
    check_cancel(cancel)
    runtime.spawn_helper_command(command)


def _require_closed(target: runtime.InstalledApplication) -> None:
    if runtime.studio_is_running(target.root / runtime.STUDIO_FILENAME):
        raise UpdateError(_BUSY)


def apply_local(
    selection: MaintenanceInfo,
    action: str,
    setup: Path | None,
    cancel: Event,
) -> str:
    """Only a staged, user-confirmed utility may start a local installer or uninstaller."""
    if action not in ACTIONS or not runtime.is_staged_helper():
        raise UpdateError(_CHANGED)
    repair = action == "repair"
    if repair and not IS_PREVIEW:
        raise UpdateError("Use the verified release download to repair Studio.")
    path = setup if repair else selection.uninstaller
    expected = selection.setup_hash if repair else selection.uninstaller_hash
    if path is None or path.suffix.casefold() != ".exe" or not expected:
        raise UpdateError(f"The installer identity is unavailable. {_REINSTALL}")
    with locked_cache(runtime.helper_cache_dir().parent / "updater-install", cancel_event=cancel):
        if inspect_installation() != selection:
            raise UpdateError(_CHANGED)
        _require_closed(selection.installation)
        with guarded_read_path(path, cancel_event=cancel) as source:
            digest = hashlib.sha256()
            while block := source.read(1024 * 1024):
                check_cancel(cancel)
                digest.update(block)
            if digest.hexdigest() != expected:
                if repair:
                    raise UpdateError("Choose the original Preview installer for this exact build.")
                raise UpdateError(
                    f"The uninstaller no longer matches this installation. {_REINSTALL}"
                )
            if inspect_installation() != selection:
                raise UpdateError(_CHANGED)
            _require_closed(selection.installation)
            check_cancel(cancel)
            args = [str(path), "/NORESTART", "/SILENT"]
            if repair:
                args.append("/NOLAUNCH=1")
            else:
                args.append("/STUDIOMAINTENANCE=1")
                if action == "reset":
                    args.append("/RESETSTUDIO=1")
            # Setup owns mutation after process creation. Release the executable guard
            # before Inno attempts self-removal or replaces files.
            process = launch_independent_process(
                args, close_fds=True, cwd=str(runtime.helper_cache_dir().parent)
            )
        if not repair:
            # The uninstaller finishes independently and clears the staged utility.
            return "uninstall"
        code = process.wait()
        if code or runtime.registered_installation() != selection.installation:
            raise UpdateError(
                "Repair did not complete. Close Studio and run the full installer again."
            )
        return "repaired"


def register_running_studio() -> bool:
    """Publish this channel's lifetime before checking for concurrent native maintenance."""
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return True
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.OpenMutexW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    app_id = runtime._UNINSTALL_KEY.split("{")[-1].split("}")[0]
    prefix = f"Local\\{app_id}-"
    # Intentionally process-owned. Windows closes this handle even on an abnormal exit.
    if not kernel.CreateMutexW(None, False, prefix + "Studio"):
        raise ctypes.WinError(ctypes.get_last_error())
    active = kernel.OpenMutexW(0x100000, False, prefix + "Maintenance")
    if active:
        kernel.CloseHandle(active)
        return False
    error = ctypes.get_last_error()
    if error != 2:  # ERROR_FILE_NOT_FOUND
        raise ctypes.WinError(error)
    return True
