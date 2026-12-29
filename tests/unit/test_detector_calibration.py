"""Independent 10-second trains, arbitrary margins and scaled, signed BDF samples."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from tests.unit.test_biosemi import write_fixture

from fpvs_studio.tools.biosemi import analyze_bdf
from fpvs_studio.tools.detector_calibration import (
    analog_channels,
    calibrate,
    read_waveform,
    read_waveform_with_codes,
)

HZ = 100
LEAD = 83


def _train() -> list[int]:
    return [1] * LEAD + [int(level) for level in "0011010101" for _ in range(HZ)] + [0] * 54


def _csv(path: Path, values: list[float], header: str = "code,detector") -> None:
    lines = [f"sample,hz,{header}"]
    for i, value in enumerate(values):
        prefix = "" if header == "status" else f"{55 if 250 <= i < 255 else 0},"
        lines.append(f"{i},{HZ},{prefix}{value}")
    path.write_text("\n".join(lines), encoding="utf-8")


@pytest.mark.parametrize("mask", [0x0100, 0x0400, 0x8000])
@pytest.mark.parametrize("inverted", [True, False])
def test_detect_bdf_mask_and_polarity(tmp_path: Path, mask: int, inverted: bool) -> None:
    bdf = tmp_path / "digital.bdf"
    # Vary the low byte and system bits while keeping one continuous epoch.
    words = [
        (mask if bool(light) != inverted else 0) | (55 if light else 0)
        | (i % 128 << 17) | ((i < HZ) << 16)
        for i, light in enumerate(_train())
    ]
    write_fixture(bdf, words, HZ)
    before = bdf.read_bytes()
    result = calibrate(bdf)
    assert result.ok and result.detector_mask == mask and result.active_low is inverted
    assert result.first_light_sample == LEAD + 2 * HZ
    assert result.detector_threshold is None and result.channel is None
    assert result.white_level is result.dark_level is None
    assert json.loads(json.dumps(result.as_dict(), allow_nan=False)) == result.as_dict()
    assert bdf.read_bytes() == before
    with pytest.raises(ValueError, match="analog"):
        read_waveform(bdf)


@pytest.mark.parametrize("issue", ["stuck", "chatter", "multiple", "repeated", "truncated"])
def test_reject_bad_calibration_train(tmp_path: Path, issue: str) -> None:
    path = tmp_path / "digital.bdf"
    words = [0x0400 * light for light in _train()]
    if issue == "stuck":
        words = [0x0400] * len(words)
    elif issue == "multiple":
        words = [word | word << 1 for word in words]
    elif issue == "repeated":
        words *= 2
    elif issue == "chatter":
        words[LEAD + 530] ^= 0x0400
    else:
        words = words[: 7 * HZ]
    write_fixture(path, words, HZ)
    result = calibrate(path)
    assert not result.ok and result.message and result.detector_mask is None
    if issue in ("multiple", "repeated"):
        assert "More than one" in result.message


def test_status_export_and_resolved_light(tmp_path: Path) -> None:
    path = tmp_path / "signals.csv"
    signal = _train()
    _csv(path, [light << 31 for light in signal], "status")
    assert calibrate(path).detector_mask == 1 << 31
    _csv(path, signal, "code,light")
    result = calibrate(path)
    assert result.ok and result.active_low is False
    assert result.detector_mask is result.detector_threshold is None
    with pytest.raises(ValueError, match="analog"):
        read_waveform(path)
    _csv(path, [1 - x for x in signal], "code,light")
    assert not calibrate(path).ok


@pytest.mark.parametrize("direction", [1, -1])
def test_analog_detector_levels_and_waveform(tmp_path: Path, direction: int) -> None:
    csv = tmp_path / "analog.csv"
    values = [direction * (light * 4 - 1 + (i % 5 - 2) * 0.01) for i, light in enumerate(_train())]
    _csv(csv, values)
    calibration = calibrate(csv)
    assert calibration.ok and calibration.active_low is (direction < 0)
    assert calibration.white_level == 3 * direction
    assert calibration.dark_level == -direction
    assert calibration.detector_threshold == direction
    assert calibration.detector_mask is None
    hz, raw, codes = read_waveform_with_codes(csv, start_sample=240, stop_sample=273)
    assert (hz, raw, codes) == (HZ, values[240:273], [(250, 55)])
    values[LEAD + 735] = -direction
    _csv(csv, values)
    assert not calibrate(csv).ok


def _analog_bdf(path: Path, *, label: str = "Erg1") -> None:
    levels = _train()
    first = LEAD + 2 * HZ
    words = [0] * len(levels)
    words[first - 1] = 55
    write_analog_fixture(path, words, [1000 if x else -1000 for x in levels], HZ, label)


def write_analog_fixture(
    path: Path, words: list[int], levels: list[int], rate: int, label: str = "Erg1"
) -> None:
    """Write raw integer signal levels with physical calibration of 10 + 0.5 * level mV."""
    assert len(words) == len(levels)
    write_fixture(path, words, rate)
    original = path.read_bytes()
    header = bytearray(original[:768])
    for pos, value, width in (
        (0, label, 16),
        (96, "mV", 8),
        (104, "-1014", 8),
        (112, "1033.5", 8),
        (120, "-2048", 8),
        (128, "2047", 8),
        (216, str(rate), 8),
    ):
        start = 256 + 2 * pos
        header[start : start + width] = value.encode().ljust(width)
    levels = levels + [0] * (-len(levels) % rate)
    with path.open("wb") as stream:
        stream.write(header)
        for record in range(len(levels) // rate):
            for level in levels[record * rate : (record + 1) * rate]:
                stream.write(level.to_bytes(3, "little", signed=True))
            offset = 768 + record * (rate * 3 + 6) + 6
            stream.write(original[offset : offset + rate * 3])


@pytest.mark.parametrize("inverted", [False, True])
def test_detector_threshold_uses_signed_bdf_calibration(tmp_path: Path, inverted: bool) -> None:
    from math import inf, nextafter

    from fpvs_studio.tools.biosemi_status import read_status

    path = tmp_path / "threshold.bdf"
    write_analog_fixture(path, [0, 7, 0, 0, 0], [0, 19, 20, 21, 0], 5)
    # One µV per count, reversed for negative gain.
    data = bytearray(path.read_bytes())
    lo, hi = ("0.4", "-0.4") if inverted else ("-0.4", "0.4")
    for pos, value in ((104, lo), (112, hi), (120, "-400"), (128, "400")):
        start = 256 + 2 * pos
        data[start : start + 8] = value.encode().ljust(8)
    path.write_bytes(data)
    for threshold, edge in [(0.02, 2), (nextafter(0.02, inf), 3)]:
        result = read_status(
            path,
            channel="Erg1",
            active_low=inverted,
            detector_threshold=-threshold if inverted else threshold,
        )
        assert result.optical == [(edge, "rising"), (4, "falling")]


def test_analog_bdf_uses_physical_units_and_common_status_clock(tmp_path: Path) -> None:
    path = tmp_path / "ergo.bdf"
    _analog_bdf(path)
    assert analog_channels(path) == ["Erg1"]
    calibration = calibrate(path)
    assert calibration.ok and calibration.channel == "Erg1" and calibration.units == "mV"
    assert calibration.white_level == 510 and calibration.dark_level == -490
    assert calibration.detector_threshold == 10
    first = LEAD + HZ * 2
    hz, values, codes = read_waveform_with_codes(
        path, channel="Erg1", start_sample=first - 2, stop_sample=first + 22
    )
    assert hz == HZ and values == [-490] * 2 + [510] * 22 and codes == [(first - 1, 55)]
    assert not calibrate(path, channel="Status").ok
    summary = analyze_bdf(
        path,
        [{"frame_index": 0, "edge": "rising", "code": 55}],
        60,
        channel="Erg1",
        active_low=False,
        detector_threshold=10,
        start_sample=first - 2,
        stop_sample=first + 22,
    )["summary"]
    assert summary["recording_format"] == "bdf_analog"
    assert summary["delay_ms"]["mean"] == 10
    assert summary["code_mask"] == 255 and summary["detector_mask"] is None
    assert summary["channel"] == "Erg1" and summary["units"] == "mV"
    with pytest.raises(ValueError, match="threshold"):
        analyze_bdf(path, [], 60, channel="Erg1")


def test_analog_and_status_match_requires_explicit_selection(tmp_path: Path) -> None:
    path = tmp_path / "two.bdf"
    levels = _train()
    write_analog_fixture(path, [light << 10 for light in levels], levels, HZ)
    assert not calibrate(path).ok
    assert calibrate(path, channel="Status").detector_mask == 1 << 10
    assert calibrate(path, channel="ERG1").channel == "Erg1"


def test_unknown_channel_requires_choice_and_fails_on_invalid_scale(tmp_path: Path) -> None:
    path = tmp_path / "signal.bdf"
    _analog_bdf(path, label="Custom")
    assert not calibrate(path).ok
    assert calibrate(path, channel="Custom").ok
    data = bytearray(path.read_bytes())
    data[256 + 208 : 256 + 216] = b"     nan"
    path.write_bytes(data)
    assert analog_channels(path) == []
    with pytest.raises(ValueError, match="scaling"):
        calibrate(path, channel="Custom")
    write_fixture(path, [0] * HZ, HZ)
    assert analog_channels(path) == []  # at a lower sample rate than Status
    with pytest.raises(ValueError, match="sample rate"):
        read_waveform(path, channel="EEG")


def test_calibration_recording_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fpvs_studio.tools import detector_calibration

    monkeypatch.setattr(detector_calibration, "_CALIBRATION_LIMIT", 20)
    path = tmp_path / "signal.csv"
    _csv(path, _train())
    with pytest.raises(ValueError, match="shorter recording"):
        calibrate(path)
