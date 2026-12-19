"""Windows active-display mode queries used by runtime refresh verification."""

from __future__ import annotations

import ctypes
import sys
from collections.abc import Sequence
from dataclasses import dataclass, replace
from math import isclose
from typing import Any

_QDC_ONLY_ACTIVE_PATHS = 0x00000002
_QDC_VIRTUAL_MODE_AWARE = 0x00000010
_QDC_VIRTUAL_REFRESH_RATE_AWARE = 0x00000040
_ERROR_SUCCESS = 0
_ERROR_INVALID_PARAMETER = 87
_ERROR_INSUFFICIENT_BUFFER = 122
_DISPLAY_DEVICE_ATTACHED_TO_DESKTOP = 0x00000001
_DISPLAY_DEVICE_PRIMARY_DEVICE = 0x00000004
_DISPLAYCONFIG_DEVICE_INFO_GET_SOURCE_NAME = 1
_DISPLAYCONFIG_PATH_ACTIVE = 0x00000001
_DISPLAYCONFIG_PATH_SUPPORT_VIRTUAL_MODE = 0x00000008
_DISPLAYCONFIG_PATH_BOOST_REFRESH_RATE = 0x00000010
_DISPLAYCONFIG_PATH_VIRTUAL_MODE_IDX_INVALID = 0xFFFF
_DISPLAYCONFIG_MODE_INFO_TYPE_SOURCE = 1
_DISPLAYCONFIG_MODE_INFO_TYPE_TARGET = 2
_DISPLAYCONFIG_MODE_INFO_TYPE_DESKTOP_IMAGE = 3
_DISPLAYCONFIG_SCALING_IDENTITY = 1
_DISPLAYCONFIG_SCANLINE_ORDERING_PROGRESSIVE = 1
_ENUM_CURRENT_SETTINGS = 0xFFFFFFFF
_DM_INTERLACED = 0x00000002
_MONITORINFOF_PRIMARY = 0x00000001

FRACTIONAL_60_REFRESH_HZ = 60.02
FRACTIONAL_60_MODE_TOLERANCE_HZ = 0.001

_UINT32 = ctypes.c_uint32
_UINT64 = ctypes.c_uint64
_LONG = ctypes.c_long
_BOOL = ctypes.c_int


class WindowsDisplayModeError(RuntimeError):
    """Raised when the exact active Windows display mode cannot be determined."""


class _VirtualRefreshQueryUnsupported(RuntimeError):
    """Signal that the Windows 11 virtual-refresh query flag is unavailable."""


class _Luid(ctypes.Structure):
    _fields_ = [("LowPart", _UINT32), ("HighPart", _LONG)]


class _DisplayConfigRational(ctypes.Structure):
    _fields_ = [("Numerator", _UINT32), ("Denominator", _UINT32)]


class _DisplayConfigPathSourceModeInfoIdxParts(ctypes.Structure):
    _fields_ = [("cloneGroupId", _UINT32, 16), ("sourceModeInfoIdx", _UINT32, 16)]


class _DisplayConfigPathSourceModeInfoIdx(ctypes.Union):
    _fields_ = [
        ("modeInfoIdx", _UINT32),
        ("parts", _DisplayConfigPathSourceModeInfoIdxParts),
    ]


class _DisplayConfigPathTargetModeInfoIdxParts(ctypes.Structure):
    _fields_ = [("desktopModeInfoIdx", _UINT32, 16), ("targetModeInfoIdx", _UINT32, 16)]


class _DisplayConfigPathTargetModeInfoIdx(ctypes.Union):
    _fields_ = [
        ("modeInfoIdx", _UINT32),
        ("parts", _DisplayConfigPathTargetModeInfoIdxParts),
    ]


class _DisplayConfigPathSourceInfo(ctypes.Structure):
    _fields_ = [
        ("adapterId", _Luid),
        ("id", _UINT32),
        ("modeInfoIdx", _DisplayConfigPathSourceModeInfoIdx),
        ("statusFlags", _UINT32),
    ]


class _DisplayConfigPathTargetInfo(ctypes.Structure):
    _fields_ = [
        ("adapterId", _Luid),
        ("id", _UINT32),
        ("modeInfoIdx", _DisplayConfigPathTargetModeInfoIdx),
        ("outputTechnology", _UINT32),
        ("rotation", _UINT32),
        ("scaling", _UINT32),
        ("refreshRate", _DisplayConfigRational),
        ("scanLineOrdering", _UINT32),
        ("targetAvailable", _BOOL),
        ("statusFlags", _UINT32),
    ]


class _DisplayConfigPathInfo(ctypes.Structure):
    _fields_ = [
        ("sourceInfo", _DisplayConfigPathSourceInfo),
        ("targetInfo", _DisplayConfigPathTargetInfo),
        ("flags", _UINT32),
    ]


class _DisplayConfig2DRegion(ctypes.Structure):
    _fields_ = [("cx", _UINT32), ("cy", _UINT32)]


class _DisplayConfigAdditionalSignalInfo(ctypes.Structure):
    _fields_ = [
        ("videoStandard", _UINT32, 16),
        ("vSyncFreqDivider", _UINT32, 6),
        ("reserved", _UINT32, 10),
    ]


class _DisplayConfigVideoStandard(ctypes.Union):
    _fields_ = [
        ("additionalSignalInfo", _DisplayConfigAdditionalSignalInfo),
        ("videoStandard", _UINT32),
    ]


class _DisplayConfigVideoSignalInfo(ctypes.Structure):
    _fields_ = [
        ("pixelRate", _UINT64),
        ("hSyncFreq", _DisplayConfigRational),
        ("vSyncFreq", _DisplayConfigRational),
        ("activeSize", _DisplayConfig2DRegion),
        ("totalSize", _DisplayConfig2DRegion),
        ("videoStandard", _DisplayConfigVideoStandard),
        ("scanLineOrdering", _UINT32),
    ]


class _DisplayConfigTargetMode(ctypes.Structure):
    _fields_ = [("targetVideoSignalInfo", _DisplayConfigVideoSignalInfo)]


class _PointL(ctypes.Structure):
    _fields_ = [("x", _LONG), ("y", _LONG)]


class _RectL(ctypes.Structure):
    _fields_ = [("left", _LONG), ("top", _LONG), ("right", _LONG), ("bottom", _LONG)]


class _DisplayConfigSourceMode(ctypes.Structure):
    _fields_ = [
        ("width", _UINT32),
        ("height", _UINT32),
        ("pixelFormat", _UINT32),
        ("position", _PointL),
    ]


class _DisplayConfigDesktopImageInfo(ctypes.Structure):
    _fields_ = [
        ("pathSourceSize", _PointL),
        ("desktopImageRegion", _RectL),
        ("desktopImageClip", _RectL),
    ]


class _DisplayConfigModeInfoData(ctypes.Union):
    _fields_ = [
        ("targetMode", _DisplayConfigTargetMode),
        ("sourceMode", _DisplayConfigSourceMode),
        ("desktopImageInfo", _DisplayConfigDesktopImageInfo),
    ]


class _DisplayConfigModeInfo(ctypes.Structure):
    _fields_ = [
        ("infoType", _UINT32),
        ("id", _UINT32),
        ("adapterId", _Luid),
        ("data", _DisplayConfigModeInfoData),
    ]


class _DisplayConfigDeviceInfoHeader(ctypes.Structure):
    _fields_ = [
        ("type", _UINT32),
        ("size", _UINT32),
        ("adapterId", _Luid),
        ("id", _UINT32),
    ]


class _DisplayConfigSourceDeviceName(ctypes.Structure):
    _fields_ = [
        ("header", _DisplayConfigDeviceInfoHeader),
        ("viewGdiDeviceName", ctypes.c_wchar * 32),
    ]


class _DisplayDeviceW(ctypes.Structure):
    _fields_ = [
        ("cb", _UINT32),
        ("DeviceName", ctypes.c_wchar * 32),
        ("DeviceString", ctypes.c_wchar * 128),
        ("StateFlags", _UINT32),
        ("DeviceID", ctypes.c_wchar * 128),
        ("DeviceKey", ctypes.c_wchar * 128),
    ]


class _MonitorRect(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_int32), ("top", ctypes.c_int32),
        ("right", ctypes.c_int32), ("bottom", ctypes.c_int32),
    ]


class _MonitorInfoExW(ctypes.Structure):
    _fields_ = [
        ("cbSize", _UINT32),
        ("rcMonitor", _MonitorRect),
        ("rcWork", _MonitorRect),
        ("dwFlags", _UINT32),
        ("szDevice", ctypes.c_wchar * 32),
    ]


@dataclass(frozen=True)
class WindowsMonitor:
    """One independently addressable Windows desktop monitor."""

    device_name: str
    primary: bool
    pixel_width: int
    pixel_height: int
    x: int = 0
    y: int = 0
    mode: WindowsDisplayMode | None = None


def windows_window_device_name(hwnd: int) -> str:
    """Read the actual desktop output under a native window, with no nearest fallback."""
    user32 = _load_user32()
    user32.MonitorFromWindow.argtypes = [ctypes.c_void_p, _UINT32]
    user32.MonitorFromWindow.restype = ctypes.c_void_p
    user32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_MonitorInfoExW)]
    user32.GetMonitorInfoW.restype = _BOOL
    handle = user32.MonitorFromWindow(hwnd, 0)  # MONITOR_DEFAULTTONULL
    info = _MonitorInfoExW()
    info.cbSize = ctypes.sizeof(info)
    if not handle or not user32.GetMonitorInfoW(handle, ctypes.byref(info)) or not info.szDevice:
        raise WindowsDisplayModeError(
            "Windows could not identify the presentation window's display. "
            "Check the monitor connections and select the experiment display again."
        )
    return str(info.szDevice)


def query_windows_monitors() -> tuple[WindowsMonitor, ...]:
    """Enumerate desktop monitors without importing a GUI or graphics toolkit.

    The native enumeration order also supports the existing Pyglet index API.
    New callers retain the device name so topology changes cannot retarget a choice.
    """
    user32 = _load_user32()
    callback_type = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)(
        _BOOL, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(_MonitorRect), ctypes.c_ssize_t,
    )
    user32.EnumDisplayMonitors.argtypes = [
        ctypes.c_void_p, ctypes.c_void_p, callback_type, ctypes.c_ssize_t,
    ]
    user32.EnumDisplayMonitors.restype = _BOOL
    user32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_MonitorInfoExW)]
    user32.GetMonitorInfoW.restype = _BOOL
    monitors: list[WindowsMonitor] = []
    errors: list[str] = []

    def collect(handle: int, _dc: int, _rect: Any, _data: int) -> int:
        info = _MonitorInfoExW()
        info.cbSize = ctypes.sizeof(info)
        if not user32.GetMonitorInfoW(handle, ctypes.byref(info)):
            errors.append("Windows could not read a connected monitor's identity.")
            return 0
        name = str(info.szDevice).strip()
        rect = info.rcMonitor
        width, height = rect.right - rect.left, rect.bottom - rect.top
        if not name or width <= 0 or height <= 0:
            errors.append("Windows returned an incomplete connected monitor description.")
            return 0
        monitors.append(WindowsMonitor(
            name, bool(info.dwFlags & _MONITORINFOF_PRIMARY), width, height,
            rect.left, rect.top,
        ))
        return 1

    callback = callback_type(collect)
    succeeded = user32.EnumDisplayMonitors(None, None, callback, 0)
    if errors:
        raise WindowsDisplayModeError(errors[0])
    if not succeeded or not monitors:
        raise WindowsDisplayModeError("Windows could not enumerate connected monitors.")
    if len({monitor.device_name.casefold() for monitor in monitors}) != len(monitors):
        raise WindowsDisplayModeError("Windows returned ambiguous monitor identities.")
    if sum(monitor.primary for monitor in monitors) != 1:
        raise WindowsDisplayModeError("Windows did not report one active primary monitor.")
    return tuple(monitors)


class _DevModeW(ctypes.Structure):
    # Public DEVMODEW layout. Unused WCHAR arrays use the Win32 16-bit ABI
    # even when tests run on a platform with a different native wchar width.
    _fields_ = [
        ("dmDeviceName", ctypes.c_uint16 * 32),
        ("dmSpecVersion", ctypes.c_uint16),
        ("dmDriverVersion", ctypes.c_uint16),
        ("dmSize", ctypes.c_uint16),
        ("dmDriverExtra", ctypes.c_uint16),
        ("dmFields", _UINT32),
        ("printer_or_display", _UINT32 * 4),
        ("printer_fields", ctypes.c_uint16 * 5),
        ("dmFormName", ctypes.c_uint16 * 32),
        ("dmLogPixels", ctypes.c_uint16),
        ("dmBitsPerPel", _UINT32),
        ("dmPelsWidth", _UINT32),
        ("dmPelsHeight", _UINT32),
        ("dmDisplayFlags", _UINT32),
        ("dmDisplayFrequency", _UINT32),
        ("remaining_fields", _UINT32 * 8),
    ]


@dataclass(frozen=True)
class WindowsRefreshRecommendation:
    """Current timing and higher fixed modes at the presentation resolution."""

    pixel_width: int
    pixel_height: int
    higher_rates_hz: tuple[int, ...]
    current_hz: float = 60.0

    @property
    def highest_hz(self) -> int | None:
        return max(self.higher_rates_hz, default=None)


@dataclass(frozen=True)
class WindowsDisplayMode:
    """Nominal refresh mode and optional signal timing for one active Windows path."""

    display_device_name: str
    numerator: int
    denominator: int
    dynamic_refresh_enabled: bool = False
    signal_refresh_hz: float | None = None
    dynamic_refresh_known: bool = True

    def __post_init__(self) -> None:
        if self.numerator <= 0 or self.denominator <= 0:
            raise ValueError("Windows display refresh numerator and denominator must be positive.")

    @property
    def hz(self) -> float:
        return self.numerator / self.denominator

    @property
    def fraction_text(self) -> str:
        return f"{self.numerator}/{self.denominator}"


def windows_60_hz_refresh_label(
    nominal_hz: float, signal_refresh_hz: float | None,
) -> float | None:
    """Classify native 60 and 60.02 modes for Windows display selection."""

    # Windows can report exact nominal 60/1 for a progressive signal whose
    # programmed pixel clock and raster totals identify the 60.02 Hz mode.
    reported_hz = signal_refresh_hz if nominal_hz == 60.0 else nominal_hz
    if reported_hz is not None and isclose(
        reported_hz, FRACTIONAL_60_REFRESH_HZ, rel_tol=0.0,
        abs_tol=FRACTIONAL_60_MODE_TOLERANCE_HZ,
    ):
        return FRACTIONAL_60_REFRESH_HZ
    return 60.0 if nominal_hz == 60.0 else None


@dataclass(frozen=True)
class _ActiveDisplayPath:
    source_device_name: str
    numerator: int
    denominator: int
    dynamic_refresh_enabled: bool
    signal_refresh_hz: float | None = None
    dynamic_refresh_known: bool = True


def _load_user32() -> Any:
    if sys.platform != "win32":
        raise WindowsDisplayModeError(
            "Exact rational display-mode detection is available only on Windows."
        )
    win_dll = getattr(ctypes, "WinDLL", None)
    if win_dll is None:
        raise WindowsDisplayModeError("Windows User32 APIs are unavailable.")
    user32 = win_dll("user32", use_last_error=True)
    user32.GetDisplayConfigBufferSizes.argtypes = [
        _UINT32,
        ctypes.POINTER(_UINT32),
        ctypes.POINTER(_UINT32),
    ]
    user32.GetDisplayConfigBufferSizes.restype = _LONG
    user32.QueryDisplayConfig.argtypes = [
        _UINT32,
        ctypes.POINTER(_UINT32),
        ctypes.POINTER(_DisplayConfigPathInfo),
        ctypes.POINTER(_UINT32),
        ctypes.POINTER(_DisplayConfigModeInfo),
        ctypes.c_void_p,
    ]
    user32.QueryDisplayConfig.restype = _LONG
    user32.DisplayConfigGetDeviceInfo.argtypes = [ctypes.c_void_p]
    user32.DisplayConfigGetDeviceInfo.restype = _LONG
    user32.EnumDisplayDevicesW.argtypes = [
        ctypes.c_wchar_p,
        _UINT32,
        ctypes.POINTER(_DisplayDeviceW),
        _UINT32,
    ]
    user32.EnumDisplayDevicesW.restype = _BOOL
    return user32


def _windows_error(operation: str, result: int) -> WindowsDisplayModeError:
    return WindowsDisplayModeError(f"{operation} failed with Windows error {result}.")


def _primary_gdi_device_name(user32: Any) -> str:
    index = 0
    while True:
        device = _DisplayDeviceW()
        device.cb = ctypes.sizeof(_DisplayDeviceW)
        if not user32.EnumDisplayDevicesW(None, index, ctypes.byref(device), 0):
            break
        index += 1
        required_flags = _DISPLAY_DEVICE_ATTACHED_TO_DESKTOP | _DISPLAY_DEVICE_PRIMARY_DEVICE
        if int(device.StateFlags) & required_flags == required_flags:
            name = str(device.DeviceName).strip()
            if name:
                return name
    raise WindowsDisplayModeError("Windows did not report an active primary display device.")


def _source_device_name(user32: Any, path: _DisplayConfigPathInfo) -> str:
    request = _DisplayConfigSourceDeviceName()
    request.header.type = _DISPLAYCONFIG_DEVICE_INFO_GET_SOURCE_NAME
    request.header.size = ctypes.sizeof(_DisplayConfigSourceDeviceName)
    request.header.adapterId = path.sourceInfo.adapterId
    request.header.id = path.sourceInfo.id
    result = int(user32.DisplayConfigGetDeviceInfo(ctypes.byref(request)))
    if result != _ERROR_SUCCESS:
        raise _windows_error("DisplayConfigGetDeviceInfo", result)
    return str(request.viewGdiDeviceName).strip()


def _matches_mode(
    mode: _DisplayConfigModeInfo,
    expected_type: int,
    path_info: _DisplayConfigPathSourceInfo | _DisplayConfigPathTargetInfo,
) -> bool:
    return bool(
        mode.infoType == expected_type
        and mode.id == path_info.id
        and mode.adapterId.LowPart == path_info.adapterId.LowPart
        and mode.adapterId.HighPart == path_info.adapterId.HighPart
    )


def _signal_refresh_hz(
    path: _DisplayConfigPathInfo,
    modes: Sequence[_DisplayConfigModeInfo],
    query_flags: int,
) -> float | None:
    target = path.targetInfo
    source = path.sourceInfo
    if (
        target.scaling != _DISPLAYCONFIG_SCALING_IDENTITY
        or target.scanLineOrdering != _DISPLAYCONFIG_SCANLINE_ORDERING_PROGRESSIVE
        or path.flags & _DISPLAYCONFIG_PATH_BOOST_REFRESH_RATE
    ):
        return None
    virtual_mode = bool(
        query_flags & _QDC_VIRTUAL_MODE_AWARE
        and path.flags & _DISPLAYCONFIG_PATH_SUPPORT_VIRTUAL_MODE
    )
    target_index = (
        target.modeInfoIdx.parts.targetModeInfoIdx if virtual_mode
        else target.modeInfoIdx.modeInfoIdx
    )
    source_index = (
        source.modeInfoIdx.parts.sourceModeInfoIdx if virtual_mode
        else source.modeInfoIdx.modeInfoIdx
    )
    mode_index_limit = (
        min(len(modes), _DISPLAYCONFIG_PATH_VIRTUAL_MODE_IDX_INVALID)
        if virtual_mode else len(modes)
    )
    if target_index >= mode_index_limit or source_index >= mode_index_limit:
        return None
    target_mode = modes[target_index]
    source_mode = modes[source_index]
    if not (
        _matches_mode(target_mode, _DISPLAYCONFIG_MODE_INFO_TYPE_TARGET, target)
        and _matches_mode(source_mode, _DISPLAYCONFIG_MODE_INFO_TYPE_SOURCE, source)
    ):
        return None
    signal = target_mode.data.targetMode.targetVideoSignalInfo
    active_width, active_height = signal.activeSize.cx, signal.activeSize.cy
    total_width, total_height = signal.totalSize.cx, signal.totalSize.cy
    if (
        not signal.pixelRate
        or not 0 < active_width <= total_width
        or not 0 < active_height <= total_height
        or signal.scanLineOrdering != _DISPLAYCONFIG_SCANLINE_ORDERING_PROGRESSIVE
        or signal.videoStandard.additionalSignalInfo.vSyncFreqDivider
        or not all((
            signal.hSyncFreq.Numerator, signal.hSyncFreq.Denominator,
            signal.vSyncFreq.Numerator, signal.vSyncFreq.Denominator,
        ))
        or (source_mode.data.sourceMode.width, source_mode.data.sourceMode.height)
        != (active_width, active_height)
    ):
        return None
    if virtual_mode:
        desktop_index = target.modeInfoIdx.parts.desktopModeInfoIdx
        if desktop_index >= mode_index_limit:
            return None
        desktop_mode = modes[desktop_index]
        if not _matches_mode(desktop_mode, _DISPLAYCONFIG_MODE_INFO_TYPE_DESKTOP_IMAGE, target):
            return None
        desktop = desktop_mode.data.desktopImageInfo
        region = desktop.desktopImageRegion
        if (
            (desktop.pathSourceSize.x, desktop.pathSourceSize.y) != (active_width, active_height)
            or (region.right - region.left, region.bottom - region.top)
            != (active_width, active_height)
        ):
            return None

    # Windows can label the configured refresh as 60/1 even if the scan timing
    # implies a slightly different rate. Retain both without using this value as a clock.
    return int(signal.pixelRate) / (int(total_width) * int(total_height))


def _query_active_display_paths_with_flags(
    user32: Any,
    query_flags: int,
) -> list[_ActiveDisplayPath]:
    for _attempt in range(3):
        path_count = _UINT32()
        mode_count = _UINT32()
        result = int(
            user32.GetDisplayConfigBufferSizes(
                query_flags,
                ctypes.byref(path_count),
                ctypes.byref(mode_count),
            )
        )
        if (
            result == _ERROR_INVALID_PARAMETER
            and query_flags & _QDC_VIRTUAL_REFRESH_RATE_AWARE
        ):
            raise _VirtualRefreshQueryUnsupported
        if result != _ERROR_SUCCESS:
            raise _windows_error("GetDisplayConfigBufferSizes", result)
        if path_count.value <= 0:
            raise WindowsDisplayModeError("Windows reported no active display paths.")

        paths = (_DisplayConfigPathInfo * path_count.value)()
        modes = (_DisplayConfigModeInfo * max(1, mode_count.value))()
        result = int(
            user32.QueryDisplayConfig(
                query_flags,
                ctypes.byref(path_count),
                paths,
                ctypes.byref(mode_count),
                modes,
                None,
            )
        )
        if (
            result == _ERROR_INVALID_PARAMETER
            and query_flags & _QDC_VIRTUAL_REFRESH_RATE_AWARE
        ):
            raise _VirtualRefreshQueryUnsupported
        if result == _ERROR_INSUFFICIENT_BUFFER:
            continue
        if result != _ERROR_SUCCESS:
            raise _windows_error("QueryDisplayConfig", result)

        active_paths: list[_ActiveDisplayPath] = []
        available_modes = modes[:mode_count.value]
        for index in range(path_count.value):
            path = paths[index]
            if not int(path.flags) & _DISPLAYCONFIG_PATH_ACTIVE:
                continue
            if not bool(path.targetInfo.targetAvailable):
                continue
            refresh_rate = path.targetInfo.refreshRate
            active_paths.append(
                _ActiveDisplayPath(
                    source_device_name=_source_device_name(user32, path),
                    numerator=int(refresh_rate.Numerator),
                    denominator=int(refresh_rate.Denominator),
                    dynamic_refresh_enabled=bool(
                        int(path.flags) & _DISPLAYCONFIG_PATH_BOOST_REFRESH_RATE
                    ),
                    signal_refresh_hz=_signal_refresh_hz(path, available_modes, query_flags),
                    dynamic_refresh_known=bool(query_flags & _QDC_VIRTUAL_REFRESH_RATE_AWARE),
                )
            )
        return active_paths
    raise WindowsDisplayModeError(
        "Windows display topology changed repeatedly while reading the active mode."
    )


def _query_active_display_paths(user32: Any) -> list[_ActiveDisplayPath]:
    windows_11_flags = (
        _QDC_ONLY_ACTIVE_PATHS
        | _QDC_VIRTUAL_MODE_AWARE
        | _QDC_VIRTUAL_REFRESH_RATE_AWARE
    )
    try:
        return _query_active_display_paths_with_flags(user32, windows_11_flags)
    except _VirtualRefreshQueryUnsupported:
        return _query_active_display_paths_with_flags(
            user32,
            _QDC_ONLY_ACTIVE_PATHS | _QDC_VIRTUAL_MODE_AWARE,
        )


def _select_primary_display_mode(
    primary_device_name: str,
    active_paths: list[_ActiveDisplayPath],
    *,
    selected: bool = False,
) -> WindowsDisplayMode:
    display_role = "selected" if selected else "primary"
    matching = [
        path
        for path in active_paths
        if path.source_device_name.casefold() == primary_device_name.casefold()
    ]
    if not matching:
        raise WindowsDisplayModeError(
            f"Windows could not match {display_role} display {primary_device_name!r} "
            "to an active path. Reconnect the monitor or choose another display."
        )
    if len(matching) > 1:
        raise WindowsDisplayModeError(
            f"The {display_role} Windows desktop source maps to multiple active display paths. "
            "Use an extended single-primary display configuration for exact verification."
        )
    selected_path = matching[0]
    if selected_path.numerator <= 0 or selected_path.denominator <= 0:
        raise WindowsDisplayModeError(
            f"Windows reported an invalid rational refresh rate for the {display_role} display."
        )
    return WindowsDisplayMode(
        display_device_name=selected_path.source_device_name,
        numerator=selected_path.numerator,
        denominator=selected_path.denominator,
        dynamic_refresh_enabled=selected_path.dynamic_refresh_enabled,
        signal_refresh_hz=selected_path.signal_refresh_hz,
        dynamic_refresh_known=selected_path.dynamic_refresh_known,
    )


def query_windows_monitor_choices() -> tuple[WindowsMonitor, ...]:
    """Annotate the picker from one native snapshot, without probing any window."""
    monitors = query_windows_monitors()
    try:
        paths = _query_active_display_paths(_load_user32())
    except WindowsDisplayModeError:
        # The picker is advisory. The selected output still requires fresh verification.
        return monitors

    choices = []
    for monitor in monitors:
        try:
            mode = _select_primary_display_mode(monitor.device_name, paths, selected=True)
        except WindowsDisplayModeError:
            # A mirrored or changing output must not hide the other usable monitors.
            mode = None
        choices.append(replace(monitor, mode=mode))
    return tuple(choices)


def query_primary_windows_display_mode() -> WindowsDisplayMode:
    """Return the exact rational refresh mode for the active primary Windows display."""

    user32 = _load_user32()
    return _select_primary_display_mode(
        _primary_gdi_device_name(user32),
        _query_active_display_paths(user32),
    )


def query_windows_display_mode(display_device_name: str | None = None) -> WindowsDisplayMode:
    """Read the chosen Windows desktop source, defaulting to the current primary."""
    if display_device_name is None:
        return query_primary_windows_display_mode()
    if not isinstance(display_device_name, str) or not display_device_name.strip():
        raise WindowsDisplayModeError("The selected Windows display name must not be blank.")
    return _select_primary_display_mode(
        display_device_name, _query_active_display_paths(_load_user32()), selected=True,
    )


def query_windows_refresh_recommendation(
    display_device_name: str | None = None,
) -> WindowsRefreshRecommendation | None:
    """Find higher progressive modes and report fixed 60.02 Hz even without one."""
    mode = query_windows_display_mode(display_device_name)
    current_hz = windows_60_hz_refresh_label(mode.hz, mode.signal_refresh_hz)
    if mode.dynamic_refresh_enabled or current_hz is None:
        return None

    user32 = _load_user32()
    enumerate_mode = user32.EnumDisplaySettingsW
    enumerate_mode.argtypes = [ctypes.c_wchar_p, _UINT32, ctypes.POINTER(_DevModeW)]
    enumerate_mode.restype = _BOOL

    def read_mode(index: int) -> _DevModeW | None:
        settings = _DevModeW()
        settings.dmSize = ctypes.sizeof(_DevModeW)
        if not enumerate_mode(mode.display_device_name, index, ctypes.byref(settings)):
            return None
        return settings

    current = read_mode(_ENUM_CURRENT_SETTINGS)
    if current is None or not current.dmPelsWidth or not current.dmPelsHeight:
        raise WindowsDisplayModeError("Windows could not read the current display resolution.")
    if current.dmDisplayFrequency != 60:
        return None  # The mode changed between the native reads.

    resolution = (current.dmPelsWidth, current.dmPelsHeight)
    rates: set[int] = set()
    for index in range(4096):
        candidate = read_mode(index)
        if candidate is None:
            break
        if (
            (candidate.dmPelsWidth, candidate.dmPelsHeight) == resolution
            and candidate.dmBitsPerPel == current.dmBitsPerPel
            and not candidate.dmDisplayFlags & _DM_INTERLACED
            and candidate.dmDisplayFrequency > 60
        ):
            rates.add(candidate.dmDisplayFrequency)
    else:
        raise WindowsDisplayModeError("Windows returned too many display modes to compare.")

    # A resolution or mode change during enumeration invalidates the comparison.
    final = read_mode(_ENUM_CURRENT_SETTINGS)
    if final is None or (
        final.dmPelsWidth, final.dmPelsHeight, final.dmBitsPerPel, final.dmDisplayFrequency,
    ) != (*resolution, current.dmBitsPerPel, 60):
        return None
    if not rates and current_hz != FRACTIONAL_60_REFRESH_HZ:
        return None
    # DEVMODE exposes both 60 Hz modes as integer 60. Recheck the exact mode
    # on that same output before reporting a fractional rate to the operator.
    final_mode = query_windows_display_mode(mode.display_device_name)
    if final_mode.dynamic_refresh_enabled or windows_60_hz_refresh_label(
        final_mode.hz, final_mode.signal_refresh_hz,
    ) != current_hz:
        return None
    return WindowsRefreshRecommendation(*resolution, tuple(sorted(rates)), current_hz)
