"""Read-only vendor queries without loading a system driver on CI."""

from __future__ import annotations

import ctypes as c
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from tests.platform_adapters import set_module_platform

from fpvs_studio.runtime import windows_adaptive_sync as sync
from fpvs_studio.runtime.windows_adaptive_sync import AdaptiveSync

NAME = rb"\\.\DISPLAY7"


@pytest.mark.parametrize(("flags", "error", "allowed"), [
    (0, 0, True), (1, 0, False), (2, 0, True), (0, -1, None),
])
def test_nvapi_display_binding_version_and_shutdown(monkeypatch, flags, error, allowed):
    seen = []
    callbacks = {}

    def lookup(device, display_id):
        seen.append(device)
        display_id[0] = 19
        return 0

    def read(display_id, data):
        seen.extend([display_id, data.contents.version])
        data.contents.flags = flags
        return error

    def register(number, function, *argtypes):
        callbacks[number] = c.CFUNCTYPE(c.c_int, *argtypes)(function)

    register(0x0150E828, lambda: 0)
    register(0xD22BDD7E, lambda: seen.append("unload") or 0)
    register(0xAE457190, lookup, c.c_char_p, c.POINTER(c.c_uint32))
    register(0xB73D1EE9, read, c.c_uint32, c.POINTER(sync._AdaptiveData))

    def query(number):
        return c.cast(callbacks[number], c.c_void_p).value

    load = Mock(return_value=SimpleNamespace(nvapi_QueryInterface=query))
    monkeypatch.setattr(sync.c, "CDLL", load)
    assert sync._nvidia(NAME).permitted is allowed
    load.assert_called_once_with("nvapi64.dll", winmode=0x800)
    assert seen == [NAME, 19, 40 | (1 << 16), "unload"]


@pytest.mark.parametrize(("bits", "allowed"), [
    (0, False), (1, True), (2, True), (4, True), (7, True), (8, None),
])
def test_amd_uses_only_the_mapped_connected_output(monkeypatch, bits, allowed):
    assert c.sizeof(sync._Adapter) == 1572
    assert c.sizeof(sync._Display) == 552
    lib = Mock()
    allocations = []

    def create(allocate, only_present, context):
        assert only_present == 1
        context._obj.value = 12
        allocations.append(allocate)
        return 0

    def adapter_count(context, count):
        count._obj.value = 2
        return 0

    def adapters(context, values, size):
        assert size == 2 * c.sizeof(sync._Adapter)
        for index, value in enumerate(values):
            value.present, value.index = 1, 5 + index
            value.device = NAME.lower() if index else rb"\\.\DISPLAY1"
        return 0

    def outputs(context, index, count, values, force):
        assert index == 6 and force == 0
        count._obj.value = 2
        array = (sync._Display * 2).from_address(allocations[0](2 * c.sizeof(sync._Display)))
        for pos, display in enumerate(array):
            display.logical, display.adapter = 15 + pos, 6
            display.mask, display.value = 3, 3 if pos else 1
        c.cast(values, c.POINTER(c.POINTER(sync._Display)))[0] = array
        return 0

    def state(context, index, logical, current, *_):
        assert index == 6 and logical == 16
        current._obj.value = bits
        return 0

    lib.ADL2_Main_Control_Create.side_effect = create
    lib.ADL2_Adapter_NumberOfAdapters_Get.side_effect = adapter_count
    lib.ADL2_Adapter_AdapterInfo_Get.side_effect = adapters
    lib.ADL2_Display_DisplayInfo_Get.side_effect = outputs
    lib.ADL2_Display_FreeSyncState_Get.side_effect = state
    load = Mock(return_value=lib)
    monkeypatch.setattr(sync.c, "CDLL", load)
    assert sync._amd(NAME).permitted is allowed
    load.assert_called_once_with("atiadlxx.dll", winmode=0x800)
    lib.ADL2_Main_Control_Destroy.assert_called_once()
    assert sync._amd(rb"\\.\DISPLAY99") is None
    assert lib.ADL2_Main_Control_Destroy.call_count == 2
    lib.ADL2_Display_FreeSyncState_Get.assert_called_once()


def test_missing_drivers_and_unsupported_platform_do_not_imply_disabled(monkeypatch):
    load = Mock(side_effect=OSError("not installed"))
    monkeypatch.setattr(sync.c, "CDLL", load)
    set_module_platform(monkeypatch, sync, "darwin")
    assert sync.query_adaptive_sync(NAME.decode()) == AdaptiveSync()
    load.assert_not_called()
    set_module_platform(monkeypatch, sync, "win32")
    assert sync.query_adaptive_sync(NAME.decode()) == AdaptiveSync()
    if c.sizeof(c.c_void_p) == 8:
        assert load.call_count == 2


def test_hybrid_graphics_falls_through_only_for_unmatched_output(monkeypatch):
    set_module_platform(monkeypatch, sync, "win32")
    monkeypatch.setattr(sync.c, "sizeof", lambda *_: 8)
    amd = Mock(return_value=AdaptiveSync("AMD FreeSync", True))
    monkeypatch.setattr(sync, "_nvidia", Mock(side_effect=[None, AdaptiveSync("NVIDIA")]))
    monkeypatch.setattr(sync, "_amd", amd)
    assert sync.query_adaptive_sync(NAME.decode()) == amd.return_value
    assert sync.query_adaptive_sync(NAME.decode()) == AdaptiveSync("NVIDIA")
    amd.assert_called_once_with(NAME)
