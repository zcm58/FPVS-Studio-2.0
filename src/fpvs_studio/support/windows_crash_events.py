"""Read narrowly selected Windows Application Error records under the caller's token."""

from __future__ import annotations

import ctypes
import math
import ntpath
import re
import sys
import time
from collections.abc import Generator
from contextlib import closing
from ctypes import wintypes
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Literal
from xml.etree import ElementTree

_FILETIME_AT_UNIX_EPOCH = 116_444_736_000_000_000
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_EVT_QUERY_CHANNEL_PATH = 0x1
_EVT_RENDER_EVENT_XML = 1
_ERROR_INSUFFICIENT_BUFFER = 122
_ERROR_NO_MORE_ITEMS = 259
_MAX_EVENT_BYTES = 64 * 1024
_MAX_EVENT_RECORDS = 128
_SCAN_SECONDS = 1.0
_NS = "{http://schemas.microsoft.com/win/2004/08/events/event}"
_MODULE_NAME = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9._-]{0,123}\.(?:dll|exe|pyd|ocx|sys|drv|cpl)", re.I | re.ASCII,
)
_IDENTIFIER = re.compile(
    r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|"
    r"(?:^|[^A-Za-z0-9])(?:[0-9a-f]{12,}|s-1-[0-9]+(?:-[0-9]+)+|[0-9a-f]{2}(?:-[0-9a-f]{2}){5})"
    r"(?=$|[^A-Za-z0-9])",
    re.I,
)
_VERSION = re.compile(r"[0-9]+(?:\.[0-9]+)*")
_TIMESTAMP = re.compile(
    r"([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2})(?:\.([0-9]{1,7}))?Z",
)
_QUERY_TIMESTAMP_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


@dataclass(frozen=True)
class ProcessIdentity:
    creation_filetime: int
    executable: str = field(repr=False)


@dataclass(frozen=True)
class WindowsCrashEvent:
    occurred_at: str
    exception_code: str
    faulting_module: str | None = None
    faulting_module_version: str | None = None
    fault_offset: str | None = None


@dataclass(frozen=True)
class WindowsCrashLookup:
    status: Literal["matched", "not_found", "access_denied", "unavailable", "ambiguous"]
    event: WindowsCrashEvent | None = None


def safe_faulting_module(value: str) -> str | None:
    """Keep ordinary binary basenames and omit paths or identifying names."""
    return value if _MODULE_NAME.fullmatch(value) and not _IDENTIFIER.search(value) else None


def _windows_path(value: str) -> str | None:
    path = ntpath.normcase(value)
    if path.startswith("\\\\?\\unc\\"):
        path = "\\\\" + path[8:]
    elif path.startswith("\\\\?\\"):
        path = path[4:]
    drive, tail = ntpath.splitdrive(path)
    if not drive or not tail.startswith("\\") or path.startswith(("\\\\.\\", "\\\\?\\")):
        return None
    return ntpath.normpath(path)


def get_process_identity(pid: int) -> ProcessIdentity | None:
    """Get the process creation FILETIME and Win32 executable from a single handle."""
    if sys.platform != "win32" or not 0 < pid <= 0xFFFFFFFF:
        return None
    try:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle.restype = wintypes.BOOL
        filetime_pointer = ctypes.POINTER(wintypes.FILETIME)
        kernel.GetProcessTimes.argtypes = [wintypes.HANDLE, *([filetime_pointer] * 4)]
        kernel.GetProcessTimes.restype = wintypes.BOOL
        kernel.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
        ]
        kernel.QueryFullProcessImageNameW.restype = wintypes.BOOL
    except (OSError, AttributeError):
        return None
    handle = kernel.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        creation = wintypes.FILETIME()
        exit_time = wintypes.FILETIME()
        kernel_time = wintypes.FILETIME()
        user_time = wintypes.FILETIME()
        if not kernel.GetProcessTimes(
            handle, ctypes.byref(creation), ctypes.byref(exit_time),
            ctypes.byref(kernel_time), ctypes.byref(user_time),
        ):
            return None
        buffer = ctypes.create_unicode_buffer(32768)
        length = wintypes.DWORD(len(buffer))
        if not kernel.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(length)):
            return None
        filetime = (creation.dwHighDateTime << 32) | creation.dwLowDateTime
        if not filetime or _windows_path(buffer.value) is None:
            return None
        return ProcessIdentity(filetime, buffer.value)
    finally:
        kernel.CloseHandle(handle)


def _hex_value(value: str, digits: int, *, require_prefix: bool = False) -> int | None:
    prefix = r"0[xX]" if require_prefix else r"(?:0[xX])?"
    match = re.fullmatch(prefix + rf"([0-9a-fA-F]{{1,{digits}}})", value)
    return int(match[1], 16) if match else None


def _event_timestamp(value: str) -> tuple[Decimal, str] | None:
    match = _TIMESTAMP.fullmatch(value)
    if not match:
        return None
    try:
        whole = datetime.fromisoformat(match[1]).replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    fraction = match[2] or "0"
    epoch = Decimal(int(whole.timestamp())) + Decimal(f"0.{fraction}")
    return epoch, whole.replace(microsecond=int(fraction[:6].ljust(6, "0"))).isoformat()


def _match_event(
    xml: str, *, pid: int, creation_filetime: int, executable: str,
    earliest: Decimal, latest: Decimal,
) -> WindowsCrashLookup:
    event = ElementTree.fromstring(xml)
    system = event.find(f"{_NS}System")
    if event.tag != f"{_NS}Event" or system is None:
        return WindowsCrashLookup("unavailable")
    provider = system.find(f"{_NS}Provider")
    if provider is None or provider.get("Name") != "Application Error":
        return WindowsCrashLookup("not_found")
    if system.findtext(f"{_NS}EventID") != "1000":
        return WindowsCrashLookup("not_found")
    time_node = system.find(f"{_NS}TimeCreated")
    timestamp = _event_timestamp(time_node.get("SystemTime", "")) if time_node is not None else None
    if timestamp is not None and not earliest <= timestamp[0] <= latest:
        return WindowsCrashLookup("not_found")

    fields: dict[str, str] = {}
    selected = {
        "ProcessId", "ProcessCreationTime", "AppPath", "ExceptionCode",
        "FaultingOffset", "ModuleName", "ModuleVersion",
    }
    for node in event.findall(f"{_NS}EventData/{_NS}Data"):
        name = node.get("Name", "")
        if name not in selected:
            continue
        if name in fields:
            return WindowsCrashLookup("ambiguous")
        fields[name] = (node.text or "").strip()
    actual_identity = (
        _hex_value(fields.get("ProcessId", ""), 8, require_prefix=True),
        _hex_value(fields.get("ProcessCreationTime", ""), 16, require_prefix=True),
        _windows_path(fields.get("AppPath", "")),
    )
    expected_identity = (pid, creation_filetime, executable)
    if any(actual is not None and actual != expected for actual, expected in zip(
        actual_identity, expected_identity, strict=True,
    )):
        return WindowsCrashLookup("not_found")
    code = _hex_value(fields.get("ExceptionCode", ""), 8)
    if None in actual_identity or timestamp is None or code is None:
        return WindowsCrashLookup("ambiguous")

    version = fields.get("ModuleVersion", "")
    safe_version = version if len(version) <= 64 and _VERSION.fullmatch(version) else None
    offset = _hex_value(fields.get("FaultingOffset", ""), 16)
    return WindowsCrashLookup("matched", WindowsCrashEvent(
        occurred_at=timestamp[1],
        exception_code=f"0x{code:08x}",
        faulting_module=safe_faulting_module(fields.get("ModuleName", "")),
        faulting_module_version=safe_version,
        fault_offset=f"0x{offset:x}" if offset is not None else None,
    ))


def _render_event(api: ctypes.WinDLL, handle: wintypes.HANDLE) -> str:
    used = wintypes.DWORD()
    properties = wintypes.DWORD()
    api.EvtRender(
        None, handle, _EVT_RENDER_EVENT_XML, 0, None,
        ctypes.byref(used), ctypes.byref(properties),
    )
    error = ctypes.get_last_error()
    if error != _ERROR_INSUFFICIENT_BUFFER:
        raise ctypes.WinError(error)
    if not 0 < used.value <= _MAX_EVENT_BYTES:
        raise OSError("Windows event exceeds its size limit")
    buffer = ctypes.create_unicode_buffer(used.value // ctypes.sizeof(ctypes.c_wchar))
    if not api.EvtRender(
        None, handle, _EVT_RENDER_EVENT_XML, ctypes.sizeof(buffer), buffer,
        ctypes.byref(used), ctypes.byref(properties),
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    return buffer.value


def _event_documents(query: str) -> Generator[str, None, None]:
    api = ctypes.WinDLL("wevtapi", use_last_error=True)
    api.EvtQuery.argtypes = [
        wintypes.HANDLE, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ]
    api.EvtQuery.restype = wintypes.HANDLE
    api.EvtNext.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE),
        wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
    ]
    api.EvtNext.restype = wintypes.BOOL
    api.EvtRender.argtypes = [
        wintypes.HANDLE, wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
        ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD),
    ]
    api.EvtRender.restype = wintypes.BOOL
    api.EvtClose.argtypes = [wintypes.HANDLE]
    api.EvtClose.restype = wintypes.BOOL

    deadline = time.monotonic() + _SCAN_SECONDS
    result = api.EvtQuery(None, "Application", query, _EVT_QUERY_CHANNEL_PATH)
    if not result:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        handle = wintypes.HANDLE()
        returned = wintypes.DWORD()
        for index in range(_MAX_EVENT_RECORDS + 1):
            remaining_ms = math.ceil((deadline - time.monotonic()) * 1000)
            if remaining_ms <= 0:
                raise TimeoutError("Windows event query timed out")
            if not api.EvtNext(
                result, 1, ctypes.byref(handle), remaining_ms, 0, ctypes.byref(returned),
            ):
                error = ctypes.get_last_error()
                if error == _ERROR_NO_MORE_ITEMS:
                    return
                raise ctypes.WinError(error)
            try:
                if index == _MAX_EVENT_RECORDS:
                    raise OSError("Windows event query exceeded its record limit")
                yield _render_event(api, handle)
            finally:
                api.EvtClose(handle)
    finally:
        api.EvtClose(result)


def read_windows_application_error(
    *, pid: int, creation_filetime: int, executable: str, earliest: float, latest: float,
) -> WindowsCrashLookup:
    """Look for a unique crash matching this process and bounded POSIX UTC timestamps."""
    executable_key = _windows_path(executable)
    if (
        sys.platform != "win32" or executable_key is None or not 0 < pid <= 0xFFFFFFFF
        or not 0 < creation_filetime <= 0xFFFFFFFFFFFFFFFF
        or not (math.isfinite(earliest) and math.isfinite(latest))
        or earliest > latest
    ):
        return WindowsCrashLookup("unavailable")
    # Compare the event's 100 ns timestamp against the bounds without floating-point rounding.
    created = Decimal(creation_filetime - _FILETIME_AT_UNIX_EPOCH) / 10_000_000
    lower = max(Decimal(earliest), created)
    upper = Decimal(latest)
    if lower > upper:
        return WindowsCrashLookup("unavailable")

    matched = None
    try:
        # Query at whole-second precision and enforce the requested bounds on each event.
        start = datetime.fromtimestamp(math.floor(lower), timezone.utc)
        end = datetime.fromtimestamp(math.floor(upper) + 1, timezone.utc)
        # ProcessId is a typed HexInt32 in the Application Error provider manifest.
        query = (
            "*[System[Provider[@Name='Application Error'] and (EventID=1000)"
            f" and TimeCreated[@SystemTime >= '{start:{_QUERY_TIMESTAMP_FORMAT}}'"
            f" and @SystemTime < '{end:{_QUERY_TIMESTAMP_FORMAT}}']]"
            f" and EventData[Data[@Name='ProcessId']={pid}]]"
        )
        with closing(_event_documents(query)) as events:
            for xml in events:
                lookup = _match_event(
                    xml, pid=pid, creation_filetime=creation_filetime, executable=executable_key,
                    earliest=lower, latest=upper,
                )
                if lookup.status in ("ambiguous", "unavailable"):
                    return lookup
                if lookup.event is not None:
                    if matched is not None:
                        return WindowsCrashLookup("ambiguous")
                    matched = lookup.event
    except PermissionError:
        return WindowsCrashLookup("access_denied")
    except (OSError, AttributeError, ElementTree.ParseError, OverflowError, ValueError):
        return WindowsCrashLookup("unavailable")
    return WindowsCrashLookup("matched", matched) if matched else WindowsCrashLookup("not_found")
