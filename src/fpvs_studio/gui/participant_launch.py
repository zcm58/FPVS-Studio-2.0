"""Participant session preparation shared by Studio's Home and Run launch surfaces."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from fpvs_studio.core.execution import ParticipantMetadata
from fpvs_studio.core.models import DisplaySettings
from fpvs_studio.core.session_plan import SessionPlan
from fpvs_studio.gui.document import LaunchSummary, ProjectDocument
from fpvs_studio.gui.monitor_selection_dialog import selected_display_options
from fpvs_studio.runtime.gamepad import CONTINUE_WARNING, RESPONSE_WARNING, GamepadVisit


@dataclass(frozen=True)
class ParticipantLaunchDetails:
    """Launch-time participant details and optional ephemeral test scope."""

    participant_number: str
    participant_metadata: ParticipantMetadata | None = None
    manual_removed_electrodes: tuple[str, ...] = ()
    selected_condition_ids: tuple[str, ...] | None = None


@dataclass(frozen=True)
class LaunchTaskResult:
    """Prepared session plan plus the resulting launch summary."""

    session_plan: SessionPlan
    summary: LaunchSummary


@dataclass(frozen=True)
class PreparedParticipantLaunch:
    recording_backend: str
    session_plan: SessionPlan | None
    launch: Callable[[], LaunchTaskResult]


def checked_launch(
    launch: Callable[[], LaunchTaskResult], visit: GamepadVisit,
) -> Callable[[], LaunchTaskResult]:
    """Carry local verification into one worker callback, including Qt presentation."""

    def run() -> LaunchTaskResult:
        with visit.activate():
            result = launch()
        if visit.lost_navigation:
            result.summary.warnings.append(CONTINUE_WARNING)
        if visit.lost_responses and RESPONSE_WARNING not in result.summary.warnings:
            result.summary.warnings.append(RESPONSE_WARNING)
        return result

    return run


def prepare_participant_launch(
    document: ProjectDocument, details: ParticipantLaunchDetails, refresh_hz: float,
    participant_session_number: int | None, *, local_display: DisplaySettings | None,
    display_device_name: str | None, owner_alive: Callable[[], bool] = lambda: True,
) -> PreparedParticipantLaunch:
    """Prepare the visit here. Playback and local display persistence run in the worker."""
    backend = document.validate_recording_launch()
    number = details.participant_number
    if not document.experiment_test_mode_enabled:
        document.update_manual_removed_electrodes(number, details.manual_removed_electrodes)
        document.save()
        if not owner_alive():
            raise RuntimeError("The project window closed during launch preparation.")
    seeds = document.prepare_participant_randomization(number, participant_session_number)
    plan = None
    if local_display is None:
        plan = document.compile_session(
            refresh_hz=refresh_hz, condition_ids=details.selected_condition_ids,
            resolved_seeds=seeds,
        )

    def launch() -> LaunchTaskResult:
        compiled = plan
        if local_display is not None:
            from fpvs_studio.gui.local_test_display_dialog import save_local_test_resolution

            save_local_test_resolution(document, local_display)
            compiled = document.compile_session(
                refresh_hz=refresh_hz, condition_ids=details.selected_condition_ids,
                resolved_seeds=seeds, local_display=local_display,
            )
        assert compiled is not None
        summary = document.launch_compiled_session(
            compiled, participant_number=number, participant_metadata=details.participant_metadata,
            participant_session_number=participant_session_number, display_index=None,
            fullscreen=True, **selected_display_options(display_device_name),
        )
        return LaunchTaskResult(session_plan=compiled, summary=summary)

    return PreparedParticipantLaunch(backend, plan, launch)
