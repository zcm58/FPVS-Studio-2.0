"""On-demand timing checks are independent of launches and real displays."""

from __future__ import annotations

import csv
from dataclasses import replace
from datetime import UTC, datetime
from fractions import Fraction
from itertools import accumulate
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from tests.platform_adapters import set_module_platform

from fpvs_studio.engines import display_probe as probe
from fpvs_studio.runtime import display_diagnostics as diag
from fpvs_studio.runtime.display_mode import native_windows_mode
from fpvs_studio.runtime.windows_adaptive_sync import AdaptiveSync
from fpvs_studio.runtime.windows_display import WindowsDisplayMode, WindowsMonitor

NAME = r"\\.\DISPLAY12"
MODE = WindowsDisplayMode(NAME, 60, 1)
SIZE = (1920, 1080)
MONITOR = WindowsMonitor(NAME, False, *SIZE, x=1920, mode=MODE)
START = datetime(2026, 12, 17, 12, tzinfo=UTC)
FIXED = AdaptiveSync("Test driver", False)


def sample(multiples=(1.0,) * 240, mode=MODE):
    stamps = tuple(accumulate((m / mode.hz for m in multiples), initial=1200.0))
    return probe.FlipSample(stamps, 30, True, True, 1)


@pytest.mark.parametrize("mode", [
    MODE, WindowsDisplayMode(NAME, 60_000, 1001), WindowsDisplayMode(NAME, 6002, 100),
    WindowsDisplayMode(NAME, 240, 1),
])
def test_exact_fraction_and_cumulative_timing(mode):
    report = diag.assess_flips(mode, SIZE, FIXED, sample(mode=mode), START)
    assert report.rate_matches and report.stable
    assert report.vsync == "Consistent"
    assert report.variable_refresh == "Disabled in settings"
    assert report.measured_hz == pytest.approx(mode.hz)
    assert report.jitter_ms < 1e-8
    assert report.drift_ms == pytest.approx(0, abs=1e-6)
    assert report.short_count == report.late_count == report.estimated_misses == 0


@pytest.mark.parametrize(("swaps", "requested", "wait", "status"), [
    (0, True, True, "Check VSync"), (-1, True, True, "Check VSync"),
    (2, True, True, "Check VSync"), (None, True, True, "Unconfirmed"),
    (1, False, True, "Check VSync"), (1, None, True, "Unconfirmed"),
    (1, True, False, "Check VSync"),
])
def test_steady_average_does_not_prove_sync(swaps, requested, wait, status):
    raw = replace(sample(), swap_interval=swaps, vsync_requested=requested, wait_blanking=wait)
    report = diag.assess_flips(MODE, SIZE, FIXED, raw, START)
    assert report.stable and report.vsync == status


@pytest.mark.parametrize("origin", [0, 1200, 43_200, 604_800])
@pytest.mark.parametrize("case", ["drift", "jitter", "misses", "half"])
def test_exact_diagnostic_thresholds_do_not_depend_on_clock_origin(origin, case):
    mode = WindowsDisplayMode(NAME, 60_000, 1001)
    period = Fraction(1001, 60_000)
    count = 240

    def assess(extra_us):
        offset = Fraction(extra_us, 1_000_000)
        if case == "drift":
            lengths = [period + (period + offset) / count] * count
        elif case == "jitter":
            jitter = Fraction(1, 2000) + offset
            lengths = [period + jitter, period - jitter] * (count // 2)
        else:
            lengths = [period] * count
            lengths[15] = period * (5 if case == "misses" else 3) / 2 + offset
        stamps = tuple(map(float, accumulate(lengths, initial=origin)))
        raw = probe.FlipSample(stamps, 30, True, True, 1)
        return diag.assess_flips(mode, SIZE, FIXED, raw, START)

    below, exact, above = (assess(us) for us in (-1, 0, 1))
    if case == "misses":
        assert [r.estimated_misses for r in (below, exact, above)] == [1, 2, 2]
    elif case == "half":
        assert [r.late_count for r in (below, exact, above)] == [0, 0, 1]
    else:
        assert below.stable and exact.stable and not above.stable


def test_balanced_fast_and_slow_frames_are_not_stable():
    report = diag.assess_flips(MODE, SIZE, FIXED, sample([0.2, 1.8] * 20), START)
    assert report.rate_matches
    assert report.short_count == report.late_count == report.estimated_misses == 20
    assert not report.stable and report.vsync == "Check VSync"
    assert report.jitter_ms == pytest.approx(1000 * 0.8 / 60)
    assert report.frames[0].drift_ms < 0
    assert report.frames[-1].drift_ms == pytest.approx(0, abs=1e-6)


@pytest.mark.parametrize(("multiples", "late", "missed", "matches"), [
    ([0.5, 1.5] * 10, 0, 0, True),
    ([0.9, 1.1] * 20, 0, 0, True),
    ([1] * 239 + [4], 1, 3, False),
    ([1] * 239 + [2], 1, 1, True),
    ([1.0045] * 240, 0, 0, True),  # Within 0.5 percent, more than a frame of drift.
    ([0.01] * 240, 0, 0, False),
])
def test_thresholds_and_separate_missed_refresh_estimate(multiples, late, missed, matches):
    report = diag.assess_flips(MODE, SIZE, FIXED, sample(multiples), START)
    assert report.rate_matches is matches
    assert not report.stable and report.vsync != "Consistent"
    assert report.estimated_misses == missed and report.late_count == late
    assert report.drift_ms == pytest.approx((sum(multiples) - len(multiples)) * 1000 / 60,
                                            abs=1e-6)


@pytest.mark.parametrize("stamps", [
    (), (1, 2), (1, 1, 2), (2, 4, 3), (1, 2, float("nan")), (1, 2, float("inf")),
])
def test_unusable_sample_has_no_verdict(stamps):
    with pytest.raises(ValueError, match="Run the check again"):
        diag.assess_flips(MODE, SIZE, FIXED, replace(sample(), timestamps_s=stamps), START)


@pytest.mark.parametrize(("drr", "known", "allowed", "verdict"), [
    (True, True, False, "Windows DRR on"), (False, False, False, "Unconfirmed"),
    (False, True, None, "Unconfirmed"), (False, True, True, "Check driver"),
])
def test_variable_refresh_is_independent_of_stable_timing(drr, known, allowed, verdict):
    mode = replace(MODE, dynamic_refresh_enabled=drr, dynamic_refresh_known=known)
    report = diag.assess_flips(mode, SIZE, AdaptiveSync("Vendor", allowed), sample(), START)
    assert report.stable and report.variable_refresh == verdict
    assert report.windows_drr == ("On" if drr else "Off" if known else "Unknown")


def test_explicit_csv_round_trip_preserves_zero_flags_and_every_interval(tmp_path):
    raw = replace(sample([1, 4, 0.25, 1]), swap_interval=0)
    report = diag.assess_flips(MODE, SIZE, AdaptiveSync(), raw, START)
    path = tmp_path / "display.csv"
    assert not list(tmp_path.iterdir())
    diag.export_display_csv(path, report)
    assert path.read_bytes().startswith(b"\xef\xbb\xbf")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.reader(stream))
    split = rows.index([])
    summary = dict(rows[:split])
    assert summary["Windows display"] == NAME
    assert summary["WGL swap interval"] == "0"
    assert summary["Adaptive sync allowed"] == "Unknown"
    assert summary["Warm-up flips excluded"] == "30"
    assert summary["Measured intervals"] == "4"
    assert summary["Late intervals"] == summary["Short intervals"] == "1"
    assert summary["Estimated missed refreshes"] == "3"
    assert rows[split + 1][0] == "Interval"
    data = rows[split + 2:]
    assert len(data) == 4
    assert [int(row[0]) for row in data] == [1, 2, 3, 4]
    assert [int(row[-1]) for row in data] == [0, 3, 0, 0]
    assert float(data[-1][4]) == pytest.approx(report.drift_ms)
    assert float(data[0][1]) == pytest.approx(1000 / 60)
    assert float(data[1][3]) == pytest.approx(50)
    assert float(data[-1][1]) == pytest.approx(1000 * 4 / report.measured_hz)


def test_export_fails_without_truncating_a_previous_file(tmp_path, monkeypatch):
    path = tmp_path / "report.csv"
    path.write_text("original", encoding="utf8")
    monkeypatch.setattr("fpvs_studio.core.serialization.replace_file_atomically",
                        Mock(side_effect=PermissionError))
    with pytest.raises(PermissionError):
        diag.export_display_csv(path, diag.assess_flips(MODE, SIZE, FIXED, sample(), START))
    assert path.read_text(encoding="utf8") == "original"
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize("when", ["before", "after", "ignored", "cancel", "normal"])
def test_selected_display_lifecycle(monkeypatch, when):
    changed = (replace(MONITOR, mode=WindowsDisplayMode(NAME, 120, 1)),)
    first = changed if when == "before" else (MONITOR,)
    second = changed if when == "after" else (MONITOR,)
    if when == "ignored":
        first = ()
    monkeypatch.setattr(diag, "query_windows_monitor_choices", Mock(side_effect=[first, second]))
    driver, capture = Mock(return_value=FIXED), Mock(return_value=sample())
    monkeypatch.setattr(diag, "query_adaptive_sync", driver)
    monkeypatch.setattr(diag, "capture_display_flips", capture)
    event = Event()
    if when == "cancel":
        event.set()
        assert diag.check_display(MONITOR, event) is None
    elif when == "normal":
        report = diag.check_display(MONITOR, event)
        driver.assert_called_once_with(NAME)
        assert report and report.mode == MODE
    else:
        with pytest.raises(RuntimeError, match="mode changed"):
            diag.check_display(MONITOR, event)
    if when in {"normal", "after"}:
        capture.assert_called_once_with(native_windows_mode(MODE), SIZE, event)
    else:
        capture.assert_not_called()


@pytest.mark.parametrize("case", [
    "normal", "cancel", "escape", "hotplug", "windowed", "resolution", "missing", "timeout",
    "flip_error", "cancel_start", "graphics_error",
])
def test_probe_excludes_warmup_and_always_releases_window(monkeypatch, case):
    set_module_platform(monkeypatch, probe, "win32")
    event = Event()
    hooks = Mock()
    modules = SimpleNamespace(visual=object(), event=hooks)
    hooks.getKeys.return_value = ["escape"] if case == "escape" else []
    if case == "cancel_start":
        event.set()
    window = SimpleNamespace(
        size=SIZE if case != "resolution" else (500, 500), waitBlanking=True,
        winHandle=SimpleNamespace(fullscreen=case != "windowed", vsync=True),
        close=Mock(), mouseVisible=False,
    )
    times = iter(range(1000))

    def flip():
        n = next(times)
        if case == "flip_error":
            raise RuntimeError("flip failed")
        if case == "cancel" and n == 50:
            event.set()
        return None if case == "missing" else n / 60

    window.flip = Mock(side_effect=flip)
    build, create = Mock(return_value={"fullscr": True}), Mock(return_value=window)
    confirm = Mock(side_effect=[None, RuntimeError("wrong output") if case == "hotplug" else None])
    monkeypatch.setattr(probe, "load_psychopy_modules", lambda: modules)
    monkeypatch.setattr(probe, "build_refresh_probe_window_kwargs", build)
    monkeypatch.setattr(probe, "create_presentation_window", create)
    monkeypatch.setattr(probe, "confirm_windows_window_display", confirm)
    monkeypatch.setattr(probe, "_swap_interval", lambda: 1)
    if case == "timeout":
        monkeypatch.setattr(probe, "monotonic", Mock(side_effect=[0, 13]))
    if case == "graphics_error":
        monkeypatch.setattr(probe, "GraphicsLifetime", Mock(side_effect=RuntimeError("GL")))
    if case in {"normal", "cancel", "escape", "cancel_start"}:
        result = probe.capture_display_flips(native_windows_mode(MODE), SIZE, event)
        if case == "normal":
            assert result.timestamps_s == tuple(n / 60 for n in range(30, 271))
            assert result.swap_interval == 1 and result.warmup_flips == 30
            assert window.flip.call_count == 271
            assert confirm.call_count == 2
            options = {
                "display_device_name": NAME, "verified_display_mode": native_windows_mode(MODE),
            }
            build.assert_called_once_with(options)
            confirm.assert_called_with(window, options)
            assert create.call_args.args[1]["color"] == "gray"
            hooks.clearEvents.assert_called_once_with(eventType="keyboard")
        else:
            assert result is None
    else:
        with pytest.raises(RuntimeError):
            probe.capture_display_flips(native_windows_mode(MODE), SIZE, event)
    if case == "cancel_start":
        create.assert_not_called()
    else:
        window.close.assert_called_once()
        assert window.mouseVisible


@pytest.mark.parametrize("supported", [False, True, None])
def test_wgl_unknown_is_distinct_from_driver_disabled(monkeypatch, supported):
    extensions = Mock()
    extensions.have_extension.return_value = supported
    extensions.wglGetSwapIntervalEXT.return_value = 0
    load = Mock(return_value=extensions, side_effect=ImportError if supported is None else None)
    monkeypatch.setattr(probe, "import_module", load)
    assert probe._swap_interval() == (0 if supported else None)
