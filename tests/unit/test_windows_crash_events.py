from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock
from xml.etree import ElementTree

import pytest

from fpvs_studio.support import windows_crash_events as collector

PID = 4321
EXECUTABLE = r"C:\Program Files\FPVS Studio\FPVS Studio.exe"
START = datetime(2026, 1, 18, 7, 30, tzinfo=timezone.utc).timestamp()
FILETIME = 116_444_736_000_000_000 + int(START) * 10_000_000


def _event(
    *, data: dict[str, str | None] | None = None, provider: str = "Application Error",
    event_id: str = "1000", time: str = "2026-01-18T07:30:19.1234567Z",
) -> str:
    event = ElementTree.Element(
        "Event", xmlns="http://schemas.microsoft.com/win/2004/08/events/event",
    )
    system = ElementTree.SubElement(event, "System")
    ElementTree.SubElement(system, "Provider", Name=provider)
    ElementTree.SubElement(system, "EventID").text = event_id
    ElementTree.SubElement(system, "TimeCreated", SystemTime=time)
    ElementTree.SubElement(system, "Execution", ProcessID=str(PID))
    ElementTree.SubElement(system, "Computer").text = "private-hostname"
    event_data = ElementTree.SubElement(event, "EventData")
    fields = {
        "ProcessId": hex(PID),
        "ProcessCreationTime": hex(FILETIME),
        "AppPath": EXECUTABLE,
        "ModuleName": "KERNELBASE.DLL",
        "ModuleVersion": "10.0.26100.1",
        "ExceptionCode": "C0000005",
        "FaultingOffset": "000000000000a10F",
        "ModulePath": r"C:\Synthetic Profile\Private Name\KERNELBASE.DLL",
        "IntegratorReportId": "55a187e2-27d6-46b7-8e17-c0e572261f61",
    }
    for name, value in (fields | (data or {})).items():
        if value is not None:
            ElementTree.SubElement(event_data, "Data", Name=name).text = value
    return ElementTree.tostring(event, encoding="unicode")


@pytest.fixture(autouse=True)
def _windows_api_branch(monkeypatch):
    monkeypatch.setattr(collector, "sys", SimpleNamespace(platform="win32"))


def _lookup(monkeypatch, *records: str, earliest: float = START, latest: float = START + 30):
    def documents(query):
        assert "Application Error" in query and "EventID=1000" in query
        assert "TimeCreated" in query
        assert f"EventData[Data[@Name='ProcessId']={PID}]" in query
        assert EXECUTABLE not in query
        yield from records

    monkeypatch.setattr(collector, "_event_documents", documents)
    return _read_lookup(earliest=earliest, latest=latest)


def _read_lookup(*, earliest=START, latest=START + 30):
    return collector.read_windows_application_error(
        pid=PID, creation_filetime=FILETIME, executable=EXECUTABLE,
        earliest=earliest, latest=latest,
    )


def test_only_sanitized_facts_are_exposed_after_matching_full_identity(monkeypatch):
    record = _event(data={"AppPath": r"\\?\c:\program files\FPVS STUDIO\FPVS STUDIO.EXE"})
    assert _lookup(monkeypatch, record) == collector.WindowsCrashLookup(
        "matched",
        collector.WindowsCrashEvent(
            occurred_at="2026-01-18T07:30:19.123456+00:00",
            exception_code="0xc0000005",
            faulting_module="KERNELBASE.DLL",
            faulting_module_version="10.0.26100.1",
            fault_offset="0xa10f",
        ),
    )


@pytest.mark.parametrize("record", [
    _event(provider="Windows Error Reporting"),
    _event(event_id="1001"),
    _event(data={"ProcessId": hex(PID + 4)}),
    _event(data={"ProcessCreationTime": hex(FILETIME + 1)}),
    _event(data={"AppPath": r"C:\Elsewhere\FPVS Studio.exe"}),
    _event(time="2026-01-18T07:29:59.999Z"),
    _event(time="2026-01-18T07:30:30.0000001Z"),
    _event(time="2026-01-18T07:30:30.0000100Z"),
])
def test_rejects_other_processes_providers_and_out_of_bounds_events(monkeypatch, record):
    assert _lookup(monkeypatch, record, earliest=START - 120).status == "not_found"


@pytest.mark.parametrize("data", [
    {"ProcessId": None},
    {"ProcessCreationTime": None},
    {"AppPath": "FPVS Studio.exe"},
    {"ExceptionCode": "0xc0000005\nprivate error text"},
])
def test_incomplete_evidence_cannot_be_promoted_to_a_native_crash(monkeypatch, data):
    assert _lookup(monkeypatch, _event(data=data)) == collector.WindowsCrashLookup("ambiguous")


def test_ignores_incomplete_events_that_conflict_with_the_target_identity(monkeypatch):
    unrelated = _event(data={"ProcessId": hex(PID + 4), "AppPath": None})
    assert _lookup(monkeypatch, unrelated, _event()).status == "matched"


@pytest.mark.parametrize("module", [
    r"C:\Synthetic Profile\Private Name\KERNELBASE.dll",
    "participant-7b71a947-cf8d-4bbe-9d01-273eb7c32301.dll",
    "participant_S-1-5-21-1234.dll",
    "participant_001122334455.dll",
    "participant_00-11-22-33-44-55.dll",
    "driver:name.dll",
    "a" * 125 + ".dll",
    "unknown",
])
def test_discards_unsafe_optional_values(monkeypatch, module):
    record = _event(data={
        "ModuleName": module, "ModuleVersion": "1.0-development", "FaultingOffset": "f" * 17,
    })
    assert _lookup(monkeypatch, record) == collector.WindowsCrashLookup(
        "matched", collector.WindowsCrashEvent(
            occurred_at="2026-01-18T07:30:19.123456+00:00",
            exception_code="0xc0000005",
        ),
    )


def test_duplicate_matching_records_are_ambiguous(monkeypatch):
    assert _lookup(monkeypatch, _event(), _event()) == collector.WindowsCrashLookup("ambiguous")


def test_malformed_xml_blocks_a_definitive_result(monkeypatch):
    assert _lookup(monkeypatch, _event(), "<incomplete") == collector.WindowsCrashLookup(
        "unavailable",
    )


@pytest.mark.parametrize(("failure", "status"), [
    (PermissionError(), "access_denied"),
    (TimeoutError(), "unavailable"),
    (OSError(), "unavailable"),
])
def test_incomplete_enumeration_blocks_a_definitive_result(monkeypatch, failure, status):
    def documents(_query):
        yield _event()
        raise failure

    monkeypatch.setattr(collector, "_event_documents", documents)
    assert _read_lookup() == collector.WindowsCrashLookup(status)


def test_no_matching_windows_record(monkeypatch):
    assert _lookup(monkeypatch) == collector.WindowsCrashLookup("not_found")


def test_non_windows_platform_and_invalid_time_bounds_do_not_query(monkeypatch):
    documents = Mock()
    monkeypatch.setattr(collector, "_event_documents", documents)
    assert _read_lookup(earliest=START + 40).status == "unavailable"
    monkeypatch.setattr(collector, "sys", SimpleNamespace(platform="darwin"))
    assert _read_lookup().status == "unavailable"
    documents.assert_not_called()


def test_native_iterator_closes_event_and_query_handles_when_match_is_ambiguous(monkeypatch):
    xml = _event()
    error = 0
    query_handle = 1000
    event_handles = iter([1001, 1002])
    closed_handles = []

    def next_event(_result, _count, handle, _timeout, _flags, returned):
        handle._obj.value = next(event_handles)
        returned._obj.value = 1
        return True

    def render(_context, _event, _flags, size, buffer, used, _properties):
        nonlocal error
        used._obj.value = (len(xml) + 1) * collector.ctypes.sizeof(collector.ctypes.c_wchar)
        if buffer is None:
            assert not size
            error = collector._ERROR_INSUFFICIENT_BUFFER
            return False
        assert size >= used._obj.value
        buffer.value = xml
        return True

    def close(handle):
        closed_handles.append(handle if isinstance(handle, int) else handle.value)
        return True

    api = SimpleNamespace(
        EvtQuery=Mock(return_value=query_handle),
        EvtNext=Mock(side_effect=next_event),
        EvtRender=Mock(side_effect=render),
        EvtClose=Mock(side_effect=close),
    )
    monkeypatch.setattr(collector.ctypes, "WinDLL", lambda *_args, **_kwargs: api, raising=False)
    monkeypatch.setattr(collector.ctypes, "get_last_error", lambda: error, raising=False)

    assert _read_lookup() == collector.WindowsCrashLookup("ambiguous")
    assert closed_handles == [1001, 1002, 1000]
