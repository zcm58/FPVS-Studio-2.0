"""The guided signal check uses saved detector samples, with no Qt or live receiver."""

from __future__ import annotations

from pathlib import Path

import pytest
from tests.unit.test_biosemi import write_fixture
from tests.unit.test_detector_calibration import write_analog_fixture

from fpvs_studio.tools.detector_calibration import calibrate

_SIGNAL = "0011010101"


def _csv(path: Path, data: list[int], hz: int, column: str = "light") -> None:
    header = "status" if column == "status" else f"code,{column}"
    with path.open("w", encoding="utf-8") as stream:
        stream.write(f"sample,hz,{header}\n")
        for i, value in enumerate(data):
            prefix = "" if column == "status" else "0,"
            stream.write(f"{i},{hz},{prefix}{value}\n")


@pytest.mark.parametrize("source", ["status", "light", "detector", "bdf", "analog_bdf"])
def test_trace_is_bounded_and_shows_original_detector_polarity(tmp_path: Path, source: str) -> None:
    hz, margin = 2048, 319
    levels = [1] * margin + [int(level) for level in _SIGNAL for _ in range(hz)] + [0] * 111
    active_low = source != "light"
    readings = [int(bool(x) != active_low) for x in levels]
    path = tmp_path / ("check.bdf" if source.endswith("bdf") else "check.csv")
    if source in {"status", "bdf"}:
        # The trace shows just the detector. Low trigger bits must not appear.
        packed = [(value << 10) | (i % 256) for i, value in enumerate(readings)]
        if source == "bdf":
            write_fixture(path, packed, hz)
        else:
            _csv(path, packed, hz, "status")
    elif source == "light":
        _csv(path, readings, hz)
    else:
        readings = [level * 2000 - 1000 for level in readings]
        # A brief excursion should survive decimation, with exact native timing.
        readings[margin + 357] += 131
        if source == "detector":
            _csv(path, readings, hz, "detector")
        else:
            write_analog_fixture(path, [0] * len(levels), readings, hz)
    result = calibrate(path)
    assert result.ok and result.active_low is active_low
    assert not result.issue and not result.recovery
    assert result.first_light_sample == margin + 2 * hz
    assert 0 < len(result.trace) <= 484
    assert "trace" not in result.as_dict()
    times = [t for t, _ in result.trace]
    assert times == sorted(set(times))
    assert times[0] == 0 and 2.0 in times and times[-1] == 10 - 1 / hz
    for t, value in result.trace:
        raw = readings[margin + round(t * hz)]
        assert value == (10 + raw * 0.5 if source == "analog_bdf" else raw)
    if source in {"analog_bdf", "detector"}:
        assert 357 / hz in times


@pytest.mark.parametrize(
    ("issue", "column", "hz"),
    [
        ("flat", "light", 100),
        ("unstable", "light", 100),
        ("too_short", "light", 100),
        ("too_long", "light", 10),
        ("sample_rate", "light", 8),
        ("ambiguous", "status", 100),
        ("polarity", "light", 100),
    ],
)
def test_no_trace_or_settings_when_check_is_inconclusive(
    tmp_path: Path, issue: str, column: str, hz: int
) -> None:
    path = tmp_path / "check.csv"
    data = [int(level) for level in _SIGNAL for _ in range(hz)]
    if issue == "flat":
        data = [1] * len(data)
    elif issue == "unstable":
        data[3 * hz] ^= 1
    elif issue == "too_short":
        data = data[:-hz]
    elif issue == "too_long":
        data *= 13
    elif issue == "ambiguous":
        data = [value * 0x0C00 for value in data]
    elif issue == "polarity":
        data = [1 - value for value in data]
    _csv(path, data, hz, column)
    result = calibrate(path)
    assert not result.ok and result.issue == issue
    assert result.message and result.recovery
    assert not result.trace and result.detector_mask is None and result.detector_threshold is None
