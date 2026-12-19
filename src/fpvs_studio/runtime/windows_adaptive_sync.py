"""Optional, read-only per-output driver settings for Windows Diagnostics.

The flags describe configuration only. Neither API measures panel scanout.
Use system driver libraries only and never substitute another display.
"""

from __future__ import annotations

import ctypes as c
import logging
import sys
from dataclasses import dataclass
from typing import Any

LOGGER = logging.getLogger(__name__)
_SYSTEM32 = 0x00000800  # LOAD_LIBRARY_SEARCH_SYSTEM32
_U32 = c.c_uint32


@dataclass(frozen=True)
class AdaptiveSync:
    source: str = "Driver"
    permitted: bool | None = None


# NVIDIA nvapi.h, NV_GET_ADAPTIVE_SYNC_DATA_V1. The low bit is
# bDisableAdaptiveSync. A clear bit does not prove G-SYNC is in operation.
class _AdaptiveData(c.Structure):
    _fields_ = [
        ("version", _U32), ("max_frame_interval", _U32), ("flags", _U32),
        ("last_refresh_count", _U32), ("last_timestamp", c.c_uint64),
        ("flip_token", _U32), ("reserved", _U32 * 3),
    ]


def _nvidia(device: bytes) -> AdaptiveSync | None:
    lib = c.CDLL("nvapi64.dll", winmode=_SYSTEM32)
    query = lib.nvapi_QueryInterface
    query.argtypes, query.restype = [_U32], c.c_void_p

    def function(code: int, *args: Any) -> Any:
        address = query(code)
        if not address:
            raise OSError("This driver does not supply the requested NVAPI function.")
        return c.CFUNCTYPE(c.c_int, *args)(address)

    # Public function IDs from NVIDIA's nvapi_interface.h.
    initialize = function(0x0150E828)
    unload = function(0xD22BDD7E)
    if initialize() != 0:
        return None
    try:
        lookup = function(0xAE457190, c.c_char_p, c.POINTER(_U32))
        display_id = _U32()
        if lookup(device, c.byref(display_id)) != 0:
            return None
        read = function(0xB73D1EE9, _U32, c.POINTER(_AdaptiveData))
        data = _AdaptiveData(version=c.sizeof(_AdaptiveData) | (1 << 16))
        if read(display_id, c.byref(data)) != 0:
            return AdaptiveSync("NVIDIA")
        return AdaptiveSync("NVIDIA Adaptive Sync", not bool(data.flags & 1))
    finally:
        unload()


# AMD ADL SDK adl_structures.h, Win64 AdapterInfo and ADLDisplayInfo layouts.
class _Adapter(c.Structure):
    _fields_ = [
        ("size", c.c_int), ("index", c.c_int), ("udid", c.c_char * 256),
        ("pci", c.c_int * 4), ("name", c.c_char * 256), ("device", c.c_char * 256),
        ("present", c.c_int), ("exists", c.c_int), ("paths", c.c_char * 768),
        ("os_index", c.c_int),
    ]


class _Display(c.Structure):
    _fields_ = [
        ("logical", c.c_int), ("physical", c.c_int), ("adapter", c.c_int),
        ("physical_adapter", c.c_int), ("controller", c.c_int), ("names", c.c_char * 512),
        ("types", c.c_int * 3), ("mask", c.c_int), ("value", c.c_int),
    ]


def _read_freesync(lib: Any, context: c.c_void_p, device: bytes) -> AdaptiveSync | None:
    count = c.c_int()
    if lib.ADL2_Adapter_NumberOfAdapters_Get(context, c.byref(count)) or not 0 < count.value <= 256:
        return None
    adapters = (_Adapter * count.value)()
    for item in adapters:
        item.size = c.sizeof(_Adapter)
    if lib.ADL2_Adapter_AdapterInfo_Get(context, adapters, c.sizeof(adapters)):
        return None
    matches = [a.index for a in adapters if a.present and a.device.lower() == device.lower()]
    if len(matches) != 1:
        return None
    index = matches[0]
    displays = c.POINTER(_Display)()
    if lib.ADL2_Display_DisplayInfo_Get(
        context, index, c.byref(count), c.byref(displays), 0,
    ) or not displays or not 0 < count.value <= 256:
        return None
    # Both CONNECTED and MAPPED must be known and set. Never guess index zero.
    outputs = [
        d.logical for d in displays[:count.value]
        if d.adapter == index and (d.mask & d.value & 3) == 3
    ]
    if len(outputs) != 1:
        return None
    current, default, minimum, maximum = (c.c_int() for _ in range(4))
    if lib.ADL2_Display_FreeSyncState_Get(
        context, index, outputs[0], c.byref(current), c.byref(default),
        c.byref(minimum), c.byref(maximum),
    ):
        return AdaptiveSync("AMD")
    # ADL_FREESYNC_USECASE_STATIC, VIDEO and GAMING.
    if current.value & ~7:
        return AdaptiveSync("AMD")
    return AdaptiveSync("AMD FreeSync", bool(current.value))


def _amd(device: bytes) -> AdaptiveSync | None:
    lib = c.CDLL("atiadlxx.dll", winmode=_SYSTEM32)
    destroy = lib.ADL2_Main_Control_Destroy
    buffers: list[Any] = []

    # ADL allocates returned arrays through the caller. Own them until teardown.
    @c.CFUNCTYPE(c.c_void_p, c.c_int)
    def allocate(size: int) -> int | None:
        if not 0 < size <= 16 * 1024 * 1024:
            return None
        buffers.append(c.create_string_buffer(size))
        return c.addressof(buffers[-1])

    context = c.c_void_p()
    if lib.ADL2_Main_Control_Create(allocate, 1, c.byref(context)) or not context:
        return None
    try:
        return _read_freesync(lib, context, device)
    finally:
        destroy(context)


def query_adaptive_sync(device_name: str) -> AdaptiveSync:
    """Failure to identify a vendor or read its settings is an unknown result."""
    if sys.platform == "win32" and c.sizeof(c.c_void_p) == 8:
        for reader in (_nvidia, _amd):
            try:
                result = reader(device_name.encode("ascii"))
            except (OSError, AttributeError, ValueError, c.ArgumentError):
                LOGGER.debug("Adaptive sync query unavailable.", exc_info=True)
                continue
            if result is not None:
                return result
    return AdaptiveSync()
