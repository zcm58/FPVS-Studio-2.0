"""Small synthetic 24-bit BDFs. No receiver, serial port or display is opened."""

from __future__ import annotations

import json
from collections.abc import Sequence
from math import nextafter
from pathlib import Path
from typing import Any

import pytest

from fpvs_studio.tools.biosemi import analyze_bdf
from fpvs_studio.tools.biosemi_status import read_status

DARK = 0x0400
RATE = 2048


def write_fixture(
    path: Path, words: Sequence[int], hz: int = RATE, *, timing: Sequence[bytes] | None = None,
    record_duration: str = "1",
) -> None:
    """Write complete records with hz samples and a leading slower dummy EEG signal."""
    records = (len(words) + hz - 1) // hz
    padded = list(words) + [words[-1]] * (records * hz - len(words))

    def field(value: object, size: int) -> bytes:
        raw = str(value).encode("ascii")
        assert len(raw) <= size
        return raw.ljust(size)

    header = b"\xffBIOSEMI" + b"".join(
        field(x, n)
        for x, n in (
            ("synthetic", 80),
            ("fixture", 80),
            ("01.01.26", 8),
            ("01.01.01", 8),
            (768, 8),
            ("24BIT" if timing is None else "BDF+C", 44),
            (records, 8),
            (record_duration, 8),
            (2, 4),
        )
    )
    descriptors = b"".join(
        field(value, width)
        for width, eeg, status in (
            (16, "EEG" if timing is None else "BDF Annotations", "Status"),
            (80, "", ""),
            (8, "uV", ""),
            (8, -262144, -8388608),
            (8, 262143, 8388607),
            (8, -8388608, -8388608),
            (8, 8388607, 8388607),
            (80, "", ""),
            (8, 2 if timing is None else 32, hz),
            (32, "", ""),
        )
        for value in (eeg, status)
    )
    with path.open("wb") as stream:
        stream.write(header + descriptors)
        for start in range(0, len(padded), hz):
            stream.write(b"\xff" * 6 if timing is None else timing[start // hz].ljust(96, b"\0"))
            stream.write(b"".join(w.to_bytes(3, "little") for w in padded[start : start + hz]))


@pytest.mark.parametrize("second", [
    b"+1.25048828125\x14\x14\0",  # one missing sample
    b"+1.24951171875\x14\x14\0",  # one repeated sample
    b"+1.25\x14\x14\0+1.5\x150.1\x14bad_acq_skip lost data\x14\0",
    b"+1.25\x14text\x14\0", b"", b"+ABC\x14\x14\0",
])
def test_status_rejects_inconsistent_bdf_plus_clocks(tmp_path: Path, second: bytes) -> None:
    path = tmp_path / "bad-clock.bdf"
    write_fixture(path, [DARK] * (2 * RATE), timing=[b"+0.25\x14\x14\0", second])
    with pytest.raises(ValueError, match="BDF\\+"):
        read_status(path)


def test_fractional_bdf_plus_clock_preserves_native_sample_numbers(tmp_path: Path) -> None:
    path = tmp_path / "clock.bdf"
    words = [DARK] * RATE + [55, DARK]
    write_fixture(path, words, timing=[b"+0.25\x14\x14\0", b"+1.25\x14\x14\0"])
    data = read_status(path)
    assert data.triggers == [(RATE, 55)]
    assert data.optical == [(RATE, "rising"), (RATE + 1, "falling")]


def _pulse(words: list[int], start: int, width: int, code: int) -> None:
    for j in range(start, start + width):
        if code:
            words[j] |= code
        else:
            words[j] &= ~DARK


def example(path: Path, *, cycles: int = 3) -> list[dict[str, Any]]:
    """Return the matching 120-Hz plan with recurring 8, 10 and 12 sample lags."""
    words = [DARK] * round(cycles * 100 * RATE / 120)
    _pulse(words, 100, 16, 1)
    edges: list[dict[str, Any]] = []
    for index in range(cycles):
        lag = (8, 10, 12)[index % 3]
        frame = 80 + 100 * index
        sample = 100 + round(frame * RATE / 120)
        _pulse(words, sample, 16, 55)
        _pulse(words, sample + lag, 34, 0)
        for offset, edge in [(0, "rising"), (2, "falling")]:
            edges.append(
                {
                    "frame_index": frame + offset,
                    "edge": edge,
                    "code": 55 if not offset else None,
                    "requested_s": (frame + offset) / 120,
                    "event_id": f"oddball-{index + 1}",
                }
            )
    write_fixture(path, words)
    return edges


def test_sample_domain_latency_and_read_only_determinism(tmp_path: Path) -> None:
    path = tmp_path / "test.bdf"
    edges = example(path)
    original = path.read_bytes()
    report = analyze_bdf(path, edges, 120, condition_code=1)
    summary = report["summary"]
    assert summary["sample_rate_hz"] == RATE
    assert summary["sample_count"] == 3 * RATE
    assert summary["window_ms"] == 100
    assert summary["requested_window_ms"] is None
    assert summary["delay_ms"]["n"] == 3
    assert summary["delay_ms"]["mean"] == 4.8828125
    assert summary["delay_ms"]["sd"] == 0.9765625
    assert summary["delay_ms"]["p05"] == pytest.approx(4.00390625)
    assert summary["delay_ms"]["p95"] == pytest.approx(5.76171875)
    assert summary["drift_ms"] == pytest.approx(summary["requested_drift_ms"])
    assert summary["absolute_error_ms"]["n"] == 5
    assert summary["matched_edge_count"] == 6
    assert path.read_bytes() == original
    assert json.dumps(report, allow_nan=False) == json.dumps(
        analyze_bdf(path, edges, 120, condition_code=1), allow_nan=False
    )


@pytest.mark.parametrize("active_low", [True, False])
def test_mask_first_and_count_code_entry_only(tmp_path: Path, active_low: bool) -> None:
    path = tmp_path / "test.bdf"
    words = [DARK | 1] * (RATE - 4) + [DARK, DARK | 55, 55, 55, 55, DARK | 2, DARK]
    # Vary device bits 17–23 while START EPOCH drops during a held marker.
    words = [(x ^ (0 if active_low else DARK)) | (j % 128 << 17) | ((j < RATE) << 16)
             for j, x in enumerate(words)]
    write_fixture(path, words)
    raw = read_status(path, active_low=active_low)
    assert raw.triggers == [(RATE - 3, 55), (RATE + 1, 2)]
    assert raw.optical == [(RATE - 2, "rising"), (RATE + 1, "falling")]
    assert "clipped" in raw.warnings[0]


@pytest.mark.parametrize("resume", [1, RATE - 1, RATE, RATE + 1])
def test_status_rejects_a_resume_within_the_selection(tmp_path: Path, resume: int) -> None:
    path = tmp_path / "pause.bdf"
    words = [DARK] * (RATE * 2)
    words[resume] |= 1 << 16
    words[resume + 1] |= 55
    write_fixture(path, words)
    with pytest.raises(ValueError, match="epoch"):
        read_status(path)
    # Starting at the resume never bridges it.
    assert read_status(path, start_sample=resume).triggers == [(resume + 1, 55)]


@pytest.mark.parametrize("delay", [-8, 0, 8])
def test_negative_and_simultaneous_delays(tmp_path: Path, delay: int) -> None:
    path = tmp_path / "test.bdf"
    words = [DARK] * 1000
    _pulse(words, 500, 16, 30)
    _pulse(words, 500 + delay, 34, 0)
    write_fixture(path, words, 1000)
    edges = [{"frame_index": 10, "edge": "rising", "code": 30}]
    result = analyze_bdf(path, edges, 60)
    assert result["summary"]["delay_ms"]["mean"] == delay
    assert result["summary"]["delay_ms"]["sd"] is None
    assert result["summary"]["drift_ms"] is None
    assert result["summary"]["optical_gap_count"] is None
    assert result["summary"]["resolution_ms"] == 1


@pytest.mark.parametrize("offset", [-7, -1, 1, 7])
def test_delay_window_includes_only_samples_within_reported_limit(
    tmp_path: Path, offset: int
) -> None:
    path = tmp_path / "limit.bdf"
    words = [DARK] * 1200
    _pulse(words, 500, 16, 30)
    _pulse(words, 500 + offset, 34, 0)
    write_fixture(path, words, 1200)
    edges = [{"frame_index": 10, "edge": "rising", "code": 30}]
    limit = 1000 * abs(offset) / 1200
    exact = analyze_bdf(path, edges, 60, window_ms=limit)
    assert exact["events"][0]["delay_ms"] == 1000 * offset / 1200
    outside = analyze_bdf(path, edges, 60, window_ms=nextafter(limit, 0.0))
    assert outside["events"][0]["delay_ms"] is None


@pytest.mark.parametrize("offset", [-1, 1])
def test_decimal_record_duration_preserves_exact_delay(tmp_path: Path, offset: int) -> None:
    path = tmp_path / "decimal.bdf"
    words = [DARK] * 100
    _pulse(words, 50, 2, 55)
    _pulse(words, 50 + offset, 3, 0)
    write_fixture(path, words, 100, record_duration="0.3")
    edges = [{"frame_index": 0, "edge": "rising", "code": 55}]
    exact = analyze_bdf(path, edges, 60, window_ms=3.0)
    assert exact["summary"]["resolution_ms"] == 3.0
    assert exact["events"][0]["delay_ms"] == 3.0 * offset
    outside = analyze_bdf(path, edges, 60, window_ms=nextafter(3.0, 0.0))
    assert outside["events"][0]["delay_ms"] is None


def test_single_omission_recovery_and_chatter(tmp_path: Path) -> None:
    path = tmp_path / "test.bdf"
    words = [DARK] * 5000
    _pulse(words, 20, 8, 1)
    edges = []
    for i in range(5):
        sample = 100 + 1000 * i
        edges.append({"frame_index": 8 + 100 * i, "edge": "rising", "code": 55})
        if i != 3:
            _pulse(words, sample, 8, 55)
        if i != 1:
            _pulse(words, sample + 5, 10, 0)
        if i == 2:
            _pulse(words, sample + 18, 3, 0)
    write_fixture(path, words, 1000)
    result = analyze_bdf(path, edges, 100, condition_code=1)
    rows = result["events"]
    assert rows[0]["delay_ms"] == rows[4]["delay_ms"] == 5
    assert "missing" in rows[1]["reason"]
    assert "ambiguous" in rows[2]["reason"]
    assert "missing" in rows[3]["reason"]
    assert rows[3]["optical_sample"] == 3105
    assert result["summary"]["delay_ms"]["n"] == 2
    assert result["summary"]["optical_gap_count"] == 1
    assert any("chatter" in warning for warning in result["warnings"])


@pytest.mark.parametrize("hz", [60, 120, 144])
def test_alternation_no_latency_missed_transitions_and_both_polarities(
    tmp_path: Path, hz: int
) -> None:
    path = tmp_path / "alternating.bdf"
    rate = hz * 20
    words = [DARK] * rate
    _pulse(words, 40, 8, 1)
    _pulse(words, 100, 8, 55)
    for j in (0, 4, 6, 8):
        _pulse(words, 50 + 20 * j, 20, 0)
    write_fixture(path, words, rate)
    edges = [
        {"frame_index": j, "edge": "falling" if j % 2 else "rising", "code": 55 if j == 3 else None}
        for j in range(10)
    ]
    report = analyze_bdf(
        path, edges, hz, condition_code=1, pattern="alternation", software_long_frames=[2]
    )
    summary = report["summary"]
    assert summary["delay_ms"]["n"] == 0
    assert summary["delay_ms"]["mean"] is None
    assert summary["window_ms"] == pytest.approx(490 / hz)
    assert summary["unmatched_edge_count"] == 2
    assert summary["by_edge"]["rising"]["gap_count"] == 1
    assert summary["by_edge"]["falling"]["gap_count"] == 0
    assert summary["optical_gap_count"] == 1
    assert report["intervals"][1]["interval_ms"] == pytest.approx(3000 / hz)
    assert report["intervals"][1]["agreement"] is True
    assert report["events"][4]["phase_error_ms"] == pytest.approx(0)
    assert report["events"][4]["optical_sample"] == 130
    with pytest.raises(ValueError, match="half"):
        analyze_bdf(path, edges, hz, pattern="alternation", window_ms=500 / hz)


def test_disjoint_run_selection_collision_and_stuck_inputs(tmp_path: Path) -> None:
    path = tmp_path / "multi.bdf"
    words = [DARK] * 3000
    for start in (100, 2100):
        _pulse(words, start, 8, 3)
        _pulse(words, start + 100, 8, 55)
        _pulse(words, start + 106, 10, 0)
    write_fixture(path, words, 1000)
    edges = [{"frame_index": 10, "edge": "rising", "code": 55}]
    with pytest.raises(ValueError, match="Multiple"):
        analyze_bdf(path, edges, 100, condition_code=3)
    with pytest.raises(ValueError, match="Ambiguous"):
        analyze_bdf(path, edges, 100)
    with pytest.raises(ValueError, match="collides"):
        analyze_bdf(path, edges, 100, condition_code=55, stop_sample=1000)
    first = analyze_bdf(path, edges, 100, condition_code=3, stop_sample=1000)
    second = analyze_bdf(path, edges, 100, condition_code=3, start_sample=2000)
    assert first["events"][0]["trigger_sample"] == 200
    assert second["events"][0]["trigger_sample"] == 2200
    assert first["summary"]["delay_ms"] == second["summary"]["delay_ms"]
    stuck = analyze_bdf(path, edges, 100, start_sample=1000, stop_sample=2000)
    assert any("stuck" in warning for warning in stuck["warnings"])
    assert stuck["summary"]["delay_ms"]["mean"] is None
    assert stuck["summary"]["optical_gap_count"] is None
    assert stuck["summary"]["absolute_error_ms"]["max"] is None
    with pytest.raises(ValueError, match="samples"):
        read_status(path, start_sample=100, stop_sample=50)


def test_every_stimulus_retains_untriggered_bases_and_relative_drift(tmp_path: Path) -> None:
    path = tmp_path / "every.bdf"
    words = [DARK] * 2000
    _pulse(words, 100, 8, 3)
    _pulse(words, 900, 8, 55)
    edges = []
    for i in range(5):
        _pulse(words, 105 + 201 * i, 20, 0)
        edges.extend(
            [
                {
                    "frame_index": 20 * i,
                    "edge": "rising",
                    "code": {0: 3, 4: 55}.get(i),
                    "requested_s": i * 0.19,
                },
                {"frame_index": 20 * i + 2, "edge": "falling", "requested_s": i * 0.19 + 0.02},
            ]
        )
    write_fixture(path, words, 1000)
    report = analyze_bdf(path, edges, 100, pattern="stimulus", condition_code=3, codes=[55])
    assert report["summary"]["delay_ms"]["n"] == 1
    assert report["summary"]["delay_ms"]["mean"] == 9
    assert report["summary"]["drift_ms"] == pytest.approx(4)
    assert report["summary"]["requested_drift_ms"] == pytest.approx(44)
    assert report["summary"]["matched_edge_count"] == 10
    assert report["summary"]["window_ms"] == 98
    assert report["summary"]["agreement_count"] is None
    assert report["events"][2]["trigger_sample"] is None
    assert report["events"][2]["optical_sample"] == 306
    assert report["events"][2]["delay_ms"] is None
    strict = analyze_bdf(path, edges, 100, pattern="stimulus", condition_code=3, window_ms=6)
    assert strict["summary"]["requested_window_ms"] == 6
    assert strict["summary"]["delay_ms"]["n"] == 1
    assert "out_of_window" in strict["events"][8]["reason"]


def test_clipped_inverted_pulse_custom_inputs_and_polarity(tmp_path: Path) -> None:
    path = tmp_path / "inverted.bdf"
    words = [0] * 1000
    for j in range(400, 420):
        words[j] |= 0x0200
    for j in range(410, 460):
        words[j] |= 0x1000
    write_fixture(path, words, 1000)
    edges = [{"frame_index": 30, "edge": "falling", "code": 0x200}]
    result = analyze_bdf(
        path, edges, 120, code_mask=0x300, detector_mask=0x1000, start_sample=300, stop_sample=440
    )
    assert result["summary"]["delay_ms"]["mean"] == 10
    assert result["summary"]["by_edge"]["falling"]["observed"] == 1
    assert any("clipped" in warning for warning in result["warnings"])
    with pytest.raises(ValueError, match="mask"):
        analyze_bdf(path, edges, 120)


@pytest.mark.parametrize("mask", [0, 1, 0x10000, 0x0600])
def test_validate_independent_inputs(tmp_path: Path, mask: int) -> None:
    with pytest.raises(ValueError, match="masks|disjoint"):
        read_status(tmp_path / "unused", detector_mask=mask)


@pytest.mark.parametrize(
    ("offset", "value"),
    [
        (0, b"EDF"),
        (192, b"BDF+D"),
        (236, b"15"),
        (244, b"NaN"),
        (252, b"0"),
        (256, b"Status"),
        (272, b"absent"),
        (256 + 216 * 2 + 8, b"0"),
    ],
)
def test_reject_malformed_discontinuous_missing_or_duplicate_status(
    tmp_path: Path, offset: int, value: bytes
) -> None:
    path = tmp_path / "broken.bdf"
    write_fixture(path, [DARK] * RATE)
    data = bytearray(path.read_bytes())
    data[offset : offset + len(value)] = value
    path.write_bytes(data)
    with pytest.raises(ValueError):
        read_status(path)


def test_reject_truncation_and_wrong_schedules(tmp_path: Path) -> None:
    path = tmp_path / "broken.bdf"
    edges = example(path)
    with pytest.raises(ValueError, match="increasing"):
        analyze_bdf(path, edges + edges, 120)
    with pytest.raises(ValueError, match="positive"):
        analyze_bdf(path, edges, float("nan"))
    with pytest.raises(ValueError, match="trigger codes"):
        analyze_bdf(path, edges, 120, codes=[0])
    with pytest.raises(ValueError, match="compiled"):
        analyze_bdf(path, [], 120)
    path.write_bytes(path.read_bytes()[:-1])
    with pytest.raises(ValueError, match="Truncated"):
        read_status(path)


def test_lost_parity_keeps_raw_gap_and_unavailable_alignment(tmp_path: Path) -> None:
    path = tmp_path / "parity.bdf"
    words = [DARK] * 1200
    _pulse(words, 50, 8, 1)
    _pulse(words, 60, 20, 0)  # falls one refresh later than scheduled
    _pulse(words, 90, 10, 0)
    _pulse(words, 110, 10, 0)
    write_fixture(path, words, 1200)
    edges = [{"frame_index": f, "edge": "falling" if f % 2 else "rising"} for f in range(8)]
    result = analyze_bdf(
        path, edges, 120, pattern="alternation", condition_code=1, software_long_frames=[2]
    )
    assert result["summary"]["optical_gap_count"] == 1
    assert result["summary"]["agreement_count"] is None
    assert result["summary"]["matched_edge_count"] == 1
    assert result["intervals"][0]["frame_index"] is None
    assert result["intervals"][0]["interval_ms"] == pytest.approx(2000 / 120)


def test_ambiguous_and_chattering_train(tmp_path: Path) -> None:
    path = tmp_path / "trains.bdf"
    words = [DARK] * 1200
    for start in (50, 500):
        _pulse(words, start, 10, 0)
        _pulse(words, start + 20, 10, 0)
    _pulse(words, 62, 2, 0)
    write_fixture(path, words, 1200)
    edges = [{"frame_index": f, "edge": "falling" if f % 2 else "rising"} for f in range(4)]
    with pytest.raises(ValueError, match="Ambiguous optical"):
        analyze_bdf(path, edges, 120, pattern="alternation")
    result = analyze_bdf(path, edges, 120, pattern="alternation", stop_sample=110)
    assert result["summary"]["possible_chatter_count"] == 2
    assert sum(bool(r.get("possible_chatter")) for r in result["events"]) == 2
    assert result["summary"]["optical_gap_count"] == 0
    assert result["summary"]["extra_edge_count"] >= 2


def test_two_competing_code_entries_are_withheld(tmp_path: Path) -> None:
    path = tmp_path / "competing.bdf"
    words = [DARK] * 1000
    _pulse(words, 50, 8, 1)
    _pulse(words, 140, 8, 55)
    _pulse(words, 155, 8, 55)
    _pulse(words, 152, 18, 0)
    write_fixture(path, words, 1000)
    edges = [{"frame_index": 10, "edge": "rising", "code": 55}]
    result = analyze_bdf(path, edges, 100, condition_code=1)
    assert result["events"][0]["reason"] == "ambiguous_trigger"
    assert result["events"][0]["delay_ms"] is None
    assert {row["trigger_sample"] for row in result["events"][1:] if "trigger_sample" in row} == {
        50,
        140,
        155,
    }


def test_sparse_common_drift_preserves_both_sample_delays_and_phase(tmp_path: Path) -> None:
    path = tmp_path / "sparse.bdf"
    words = [DARK] * 4000
    _pulse(words, 100, 8, 1)
    edges = []
    for i, marker in enumerate((300, 1500, 2500)):
        _pulse(words, marker, 8, 55)
        _pulse(words, marker + 5, 20, 0)
        frame = i * 100 + 20
        edges.extend(
            [
                {"frame_index": frame, "code": 55, "edge": "rising"},
                {"frame_index": frame + 2, "edge": "falling"},
            ]
        )
    write_fixture(path, words, 1000)
    result = analyze_bdf(
        path, edges, 100, condition_code=1, trigger_plan=[{"code": c} for c in (1, 55, 55, 55)]
    )
    assert result["summary"]["delay_ms"]["n"] == 3
    assert result["summary"]["delay_ms"]["mean"] == 5
    assert result["summary"]["window_ms"] == 100
    assert result["summary"]["drift_ms"] == pytest.approx(200)
    assert result["summary"]["code_sequence_match"] is True


def test_held_alternation_retains_drift_and_long_interval_without_reindexing(
    tmp_path: Path,
) -> None:
    path = tmp_path / "held.bdf"
    words = [DARK] * 1200
    _pulse(words, 40, 8, 1)
    _pulse(words, 50, 30, 0)
    _pulse(words, 90, 10, 0)
    _pulse(words, 110, 10, 0)
    write_fixture(path, words, 1200)
    edges = [{"frame_index": i, "edge": "falling" if i % 2 else "rising"} for i in range(6)]
    result = analyze_bdf(
        path, edges, 120, pattern="alternation", condition_code=1, software_long_frames=[1]
    )
    assert result["summary"]["drift_ms"] == pytest.approx(2000 / 120)
    assert result["summary"]["optical_gap_count"] == 1
    assert result["intervals"][0]["interval_ms"] == 25
    assert result["intervals"][0]["agreement"] is True
    assert result["events"][1]["reason"] == "ordinal_out_of_window"


def test_wrong_code_remains_unpaired_and_visible(tmp_path: Path) -> None:
    path = tmp_path / "mismatch.bdf"
    words = [DARK] * 1000
    _pulse(words, 30, 8, 1)
    _pulse(words, 130, 8, 56)
    _pulse(words, 132, 15, 0)
    write_fixture(path, words, 1000)
    result = analyze_bdf(
        path,
        [{"frame_index": 10, "edge": "rising", "code": 55}],
        100,
        condition_code=1,
        trigger_plan=[{"code": 1}, {"code": 55}],
    )
    assert result["events"][0]["reason"] == "wrong_code_trigger"
    assert result["summary"]["code_sequence_match"] is False
    assert result["summary"]["received_codes"] == {"1": 1, "56": 1}
    assert result["summary"]["delay_ms"]["mean"] is None
    assert any(
        r.get("reason") == "unexpected_trigger_code" and r.get("code") == 56
        for r in result["events"]
    )


def test_wrong_run_and_sibling_starts_but_allow_lead_in_and_real_base_codes(
    tmp_path: Path,
) -> None:
    path = tmp_path / "multiple.bdf"
    words = [DARK] * 1000
    for t, c in [(10, 90), (50, 3), (150, 5), (250, 55), (450, 4)]:
        _pulse(words, t, 8, c)
    _pulse(words, 255, 10, 0)
    write_fixture(path, words, 1000)
    edges = [{"frame_index": 20, "edge": "rising", "code": 55}]
    plan = [
        {"code": 90, "label": "fixation_lead_in"},
        {"code": 3, "label": "condition_start"},
        {"code": 5, "label": "base_onset"},
        {"code": 55, "label": "oddball_onset"},
    ]
    with pytest.raises(ValueError, match="multiple condition"):
        analyze_bdf(
            path, edges, 100, condition_code=3, trigger_plan=plan, condition_codes=[3, 4, 5, 90]
        )
    with pytest.raises(ValueError, match="Missing intended"):
        analyze_bdf(path, edges, 100, condition_code=3, trigger_plan=plan, start_sample=400)
    result = analyze_bdf(
        path,
        edges,
        100,
        condition_code=3,
        trigger_plan=plan,
        condition_codes=[3, 4, 5, 90],
        stop_sample=400,
    )
    assert result["summary"]["code_sequence_match"] is True
    assert result["summary"]["delay_ms"]["mean"] == 5


def test_close_received_codes_cannot_share_a_light_edge(tmp_path: Path) -> None:
    path = tmp_path / "overlap.bdf"
    words = [DARK] * 2000
    _pulse(words, 100, 8, 1)
    _pulse(words, 600, 8, 55)
    _pulse(words, 740, 8, 55)
    _pulse(words, 670, 20, 0)
    write_fixture(path, words, 1000)
    edges = [{"frame_index": frame, "edge": "rising", "code": 55} for frame in (10, 110)]
    report = analyze_bdf(path, edges, 100, condition_code=1)
    assert report["summary"]["delay_ms"]["n"] == 0
    assert all(r["delay_window_ms"] < 70 for r in report["events"][:2])
    assert any("half their separation" in w for w in report["warnings"])
