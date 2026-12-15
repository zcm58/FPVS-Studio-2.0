"""Combined native display-mode and presentation-engine refresh verification."""

from __future__ import annotations

import logging
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from math import isclose, isfinite

from fpvs_studio.core.validation import (
    APPROVED_MONITOR_REFRESH_RATES_HZ,
    approved_monitor_refresh_rate,
    approved_monitor_refresh_rates_text,
    measured_refresh_matches_configured,
    nearest_approved_monitor_refresh_rate,
)
from fpvs_studio.engines.base import PresentationEngine
from fpvs_studio.runtime.display_mode import (
    DisplayModeError,
    NativeDisplayMode,
    query_native_display_mode,
    query_primary_native_display_mode,
)
from fpvs_studio.runtime.windows_display import (
    FRACTIONAL_60_MODE_TOLERANCE_HZ,
    FRACTIONAL_60_REFRESH_HZ,
    windows_60_hz_refresh_label,
)

LOGGER = logging.getLogger(__name__)
PSYCHOPY_STABILITY_RELATIVE_TOLERANCE = 0.005
# The authored 59.94 label represents 60000/1001 (59.9400599...). This narrow
# tolerance admits that display fraction without conflating it with integer 60/1.
EXACT_MODE_APPROVED_ABSOLUTE_TOLERANCE_HZ = 0.001


class DisplayRefreshVerificationError(RuntimeError):
    """Raised when native mode detection or PsychoPy stability validation fails."""


@dataclass(frozen=True)
class DisplayRefreshVerification:
    """Neutral result of native mode detection plus observed frame delivery."""

    display_mode: NativeDisplayMode
    psychopy_measured_hz: float
    approved_hz: float

    def compatible_with(self, configured_hz: float) -> bool:
        """Check a compiled rate, retaining the Windows nominal 60 mode label."""

        configured_rate = approved_monitor_refresh_rate(configured_hz)
        return configured_rate == self.approved_hz or (
            configured_rate == 60.0
            and self.approved_hz == FRACTIONAL_60_REFRESH_HZ
            and self.display_mode.platform_name == "Windows"
            and self.display_mode.exact_refresh
            and self.display_mode.hz == 60.0
            and windows_60_hz_refresh_label(60.0, self.display_mode.signal_refresh_hz)
            == FRACTIONAL_60_REFRESH_HZ
        )


def approved_refresh_for_native_mode(display_mode: NativeDisplayMode) -> float | None:
    """Classify the native refresh metadata independently of the playback probe."""

    if not display_mode.exact_refresh:
        nearest = nearest_approved_monitor_refresh_rate(display_mode.hz)
        if nearest == FRACTIONAL_60_REFRESH_HZ and not isclose(
            display_mode.hz, FRACTIONAL_60_REFRESH_HZ, rel_tol=0.0,
            abs_tol=FRACTIONAL_60_MODE_TOLERANCE_HZ,
        ):
            # Keep the existing tolerance for rounded 60 Hz native metadata.
            return 60.0 if measured_refresh_matches_configured(60.0, display_mode.hz) else None
        return nearest
    if display_mode.platform_name == "Windows":
        windows_label = windows_60_hz_refresh_label(display_mode.hz, display_mode.signal_refresh_hz)
        if windows_label is not None:
            return windows_label
    matching_rates = [
        approved_hz
        for approved_hz in APPROVED_MONITOR_REFRESH_RATES_HZ
        if isclose(
            display_mode.hz,
            approved_hz,
            rel_tol=0.0,
            abs_tol=EXACT_MODE_APPROVED_ABSOLUTE_TOLERANCE_HZ,
        )
    ]
    if len(matching_rates) != 1:
        return None
    return matching_rates[0]


def verify_primary_display_refresh(
    engine: PresentationEngine,
    *,
    runtime_options: Mapping[str, object] | None = None,
) -> DisplayRefreshVerification:
    """Verify the selected display's native mode and stable fullscreen frame delivery."""

    if sys.platform == "darwin" and getattr(engine, "engine_id", None) == "psychopy":
        from fpvs_studio.runtime.macos_session_process import verify_macos_primary_display_refresh

        try:
            options = runtime_options or {}
            selected_name = options.get("display_device_name")
            selected_index = options.get("display_index")
            if selected_name is not None and not isinstance(selected_name, str):
                raise DisplayRefreshVerificationError("Select a valid Mac presentation monitor.")
            if selected_index is not None and (
                type(selected_index) is not int or selected_index != 0
                or selected_name is not None
            ):
                raise DisplayRefreshVerificationError(
                    "Select the Mac presentation monitor by its native identity."
                )
            if selected_name is None:
                return verify_macos_primary_display_refresh()
            return verify_macos_primary_display_refresh(display_device_name=selected_name)
        except RuntimeError as exc:
            raise DisplayRefreshVerificationError(str(exc)) from exc
    return _verify_primary_display_refresh_in_process(engine, runtime_options=runtime_options)


def _verify_primary_display_refresh_in_process(
    engine: PresentationEngine,
    *,
    runtime_options: Mapping[str, object] | None = None,
) -> DisplayRefreshVerification:
    """Observe on the presentation thread; Mac callers use the bounded probe child."""

    probe_options = dict(runtime_options or {})
    selected_name = probe_options.get("display_device_name")
    selected_index = probe_options.get("display_index")
    try:
        if selected_name is not None:
            if not isinstance(selected_name, str) or not selected_name.strip():
                raise DisplayModeError("The selected display device name must not be blank.")
            if selected_index is not None:
                raise DisplayModeError("Select a display by device name or index, not both.")
        elif sys.platform == "win32" and selected_index is not None:
            from fpvs_studio.runtime.windows_display import (
                WindowsDisplayModeError,
                query_windows_monitors,
            )

            try:
                monitors = query_windows_monitors()
            except WindowsDisplayModeError as exc:
                raise DisplayModeError(str(exc)) from exc
            if type(selected_index) is not int or not 0 <= selected_index < len(monitors):
                raise DisplayModeError("The selected display index is no longer available.")
            selected_name = monitors[selected_index].device_name
            # Pin this probe to the same identity used by native verification.
            probe_options["display_index"] = None
        display_mode = (
            query_primary_native_display_mode() if selected_name is None
            else query_native_display_mode(selected_name)
        )
    except DisplayModeError as exc:
        raise DisplayRefreshVerificationError(str(exc)) from exc
    if display_mode.platform_name == "Windows":
        if isinstance(selected_name, str) and (
            display_mode.display_name.casefold() != selected_name.casefold()
        ):
            raise DisplayRefreshVerificationError(
                f"Windows returned {display_mode.display_name} for the selected display "
                f"{selected_name}. Check the display settings and select the monitor again."
            )
        probe_options["display_device_name"] = display_mode.display_name
    elif display_mode.platform_name == "macOS" and display_mode.display_device_name is not None:
        probe_options["display_device_name"] = display_mode.display_device_name
        probe_options["display_index"] = None
    if display_mode.variable_refresh_enabled:
        variable_refresh_name = display_mode.variable_refresh_label or "enabled"
        platform_guidance = (
            " In KDE System Settings > Display & Monitor, set Adaptive Sync to Never, "
            "then retry."
            if display_mode.platform_name == "Linux" and display_mode.source_name == "KScreen"
            else " Disable Adaptive Sync, VRR, or Dynamic Refresh Rate, then retry."
        )
        raise DisplayRefreshVerificationError(
            f"{display_mode.platform_name} variable refresh is {variable_refresh_name} "
            f"on presentation display {display_mode.display_name!r}. Variable refresh "
            f"must be disabled for FPVS timing.{platform_guidance}"
        )

    approved_hz = approved_refresh_for_native_mode(display_mode)
    if approved_hz is None:
        raise DisplayRefreshVerificationError(
            f"{display_mode.platform_name} reports display mode {display_mode.mode_text}, "
            "which does not match an approved FPVS refresh rate "
            f"({approved_monitor_refresh_rates_text()})."
        )

    try:
        psychopy_measured_hz = float(
            engine.measure_refresh_hz(runtime_options=probe_options)
        )
    except Exception as exc:
        raise DisplayRefreshVerificationError(
            f"PsychoPy could not confirm stable frame delivery: {exc}"
        ) from exc
    if not isfinite(psychopy_measured_hz) or psychopy_measured_hz <= 0:
        raise DisplayRefreshVerificationError(
            "PsychoPy returned an invalid display refresh measurement."
        )
    if not isclose(
        display_mode.hz,
        psychopy_measured_hz,
        rel_tol=PSYCHOPY_STABILITY_RELATIVE_TOLERANCE,
        abs_tol=0.0,
    ):
        raise DisplayRefreshVerificationError(
            f"{display_mode.platform_name} reports display mode {display_mode.mode_text}, "
            "but PsychoPy observed "
            f"{psychopy_measured_hz:.3f} Hz. Confirm the presentation display, disable "
            "variable refresh, and close graphics-intensive applications before retrying."
        )

    if display_mode.signal_refresh_hz is not None:
        LOGGER.info(
            "Display refresh for %s: nominal=%.6f Hz, scan timing=%.6f Hz, "
            "PsychoPy probe=%.6f Hz.",
            display_mode.display_name,
            display_mode.hz,
            display_mode.signal_refresh_hz,
            psychopy_measured_hz,
        )
    else:
        LOGGER.info(
            "Display refresh for %s: nominal=%.6f Hz, PsychoPy probe=%.6f Hz.",
            display_mode.display_name,
            display_mode.hz,
            psychopy_measured_hz,
        )

    return DisplayRefreshVerification(
        display_mode=display_mode,
        psychopy_measured_hz=psychopy_measured_hz,
        approved_hz=approved_hz,
    )
