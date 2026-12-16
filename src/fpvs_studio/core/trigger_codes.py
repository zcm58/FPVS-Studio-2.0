"""Shared BioSemi trigger-code validation helpers."""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from fpvs_studio.core.models import ProjectFile

LOCKED_ODDBALL_TRIGGER_CODE = 55
EARLY_STOP_CODE = 58
LINKED_RESTART_CODE = 59
SESSION_MARKERS: dict[int, Literal["early_stop", "linked_restart"]] = {
    EARLY_STOP_CODE: "early_stop", LINKED_RESTART_CODE: "linked_restart",
}
RESERVED_CODE_MESSAGE = (
    "FPVS Studio reserves 58 for early stops and 59 for linked restarts. "
    "Choose a different trigger code."
)


def reserved_assignments(project: ProjectFile) -> dict[str, int]:
    """Keep historical files readable while preventing new or replayed conflicts."""
    conflicts: dict[str, int] = {}

    def check(field: str, code: int | None) -> None:
        if code is not None and code in SESSION_MARKERS:
            conflicts[field] = code

    check("Oddball", project.settings.triggers.oddball_trigger_code)
    for condition in project.conditions:
        key = condition.condition_id
        check(f"{key} condition start", condition.trigger_code)
        if blink := condition.attentional_blink:
            check(f"{key} T2", blink.t2_trigger_code)
            check(f"{key} distractor", getattr(blink, "distractor_trigger_code", None))
    for modifier in project.condition_modifiers:
        if masking := modifier.masking:
            key = modifier.modifier_id
            if masking.catch_trial:
                check(f"{key} catch start", masking.catch_trial.trigger_code)
            if events := masking.event_triggers:
                check(f"{key} mask onset", events.mask_onset_code)
                check(f"{key} catch slot", events.catch_slot_onset_code)
    return conflicts


def require_available_codes(project: ProjectFile, previous: ProjectFile | None = None) -> None:
    conflicts = reserved_assignments(project)
    if conflicts and previous is not None:
        old = reserved_assignments(previous)
        conflicts = {key: code for key, code in conflicts.items() if old.get(key) != code}
    if conflicts:
        fields = ", ".join(f"{name} ({code})" for name, code in conflicts.items())
        raise ValueError(f"{fields}. {RESERVED_CODE_MESSAGE}")


def validate_event_trigger_code(code: object, *, label: str = "trigger") -> int:
    """Return a normal event marker code, constrained to BioSemi's one-byte range."""

    if not isinstance(code, int) or isinstance(code, bool):
        raise TypeError(f"{label} trigger code must be an integer from 1 to 255.")
    if code < 1 or code > 255:
        raise ValueError(f"{label} trigger code must be an integer from 1 to 255.")
    return code


def validate_oddball_trigger_code_policy(
    code: object,
    *,
    allow_nonstandard: bool = False,
) -> int:
    """Return an oddball marker code only when it satisfies the locked Studio policy."""

    resolved_code = validate_event_trigger_code(code, label="oddball_onset")
    if resolved_code != LOCKED_ODDBALL_TRIGGER_CODE and not allow_nonstandard:
        raise ValueError(
            "oddball_onset trigger code is locked to 55 unless "
            "allow_nonstandard_oddball_trigger_code is explicitly set."
        )
    return resolved_code


def validate_reset_trigger_code(code: object, *, label: str = "reset") -> int:
    """Return a reset marker code; BioSemi reserves 0 for reset."""

    if not isinstance(code, int) or isinstance(code, bool):
        raise TypeError(f"{label} trigger code must be the integer 0.")
    if code != 0:
        raise ValueError(f"{label} trigger code must be 0.")
    return code
