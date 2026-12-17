"""Shared BioSemi trigger-code validation helpers."""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from fpvs_studio.core.models import ProjectFile

RESET_TRIGGER_CODE = 0
LOCKED_ODDBALL_TRIGGER_CODE = 55
EARLY_STOP_CODE = 58
LINKED_RESTART_CODE = 59
SESSION_MARKERS: dict[int, Literal["early_stop", "linked_restart"]] = {
    EARLY_STOP_CODE: "early_stop", LINKED_RESTART_CODE: "linked_restart",
}
# The two session markers are sent outside playback. Idle and oddball have
# their own paths and must never be treated as session boundary events.
RESERVED_TRIGGER_CODES = {
    RESET_TRIGGER_CODE: "Idle or reset",
    LOCKED_ODDBALL_TRIGGER_CODE: "Oddball onset",
    EARLY_STOP_CODE: "Early stop",
    LINKED_RESTART_CODE: "Linked session restart",
}
RESERVED_CODE_MESSAGE = (
    f"FPVS Studio reserves {RESET_TRIGGER_CODE} for reset, {LOCKED_ODDBALL_TRIGGER_CODE} "
    f"for oddballs, {EARLY_STOP_CODE} for early stops and {LINKED_RESTART_CODE} for linked "
    "restarts."
)


def reserved_code_message(code: int, field: str = "") -> str:
    """Explain the conflicting assignment without listing unrelated codes."""
    target = f" for {field}" if field else ""
    return (
        f"FPVS Studio reserves {code} for {RESERVED_TRIGGER_CODES[code].lower()}. "
        f"Choose a different trigger code{target}."
    )


def is_reserved_assignment(code: int, *, oddball: bool = False) -> bool:
    """Only Studio's oddball event may use its own reserved code."""
    return code in RESERVED_TRIGGER_CODES and not (oddball and code == LOCKED_ODDBALL_TRIGGER_CODE)


def reserved_assignments(project: ProjectFile) -> dict[str, int]:
    """Keep historical files readable while preventing new or replayed conflicts."""
    conflicts: dict[str, int] = {}

    def check(field: str, code: int | None, *, oddball: bool = False) -> None:
        if code is not None and is_reserved_assignment(code, oddball=oddball):
            conflicts[field] = code

    check("Oddball", project.settings.triggers.oddball_trigger_code, oddball=True)
    for condition in project.conditions:
        key = condition.condition_id
        check(f"{key} condition start", condition.trigger_code)
        if blink := condition.attentional_blink:
            check(f"{key} additional target", blink.t2_trigger_code)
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


def _start_code_owners(project: ProjectFile) -> dict[int, dict[str, str]]:
    from fpvs_studio.core.masking import condition_masking

    owners: dict[int, dict[str, str]] = {}
    for condition in project.conditions:
        starts = owners.setdefault(condition.trigger_code, {})
        starts[f"condition:{condition.condition_id}"] = condition.name
        # Each masking variant exports one automatic catch start, even when
        # several conditions supply its SOAs and optional events are off.
        if project.condition_modifiers:
            masking = condition_masking(project, condition)
            if masking is not None and masking.catch_trial is not None:
                catches = owners.setdefault(masking.catch_trial.trigger_code, {})
                catches[f"catch:{masking.variant}"] = f"{masking.variant.capitalize()} catch"
    return owners


def start_code_conflicts(
    project: ProjectFile, previous: ProjectFile | None = None,
) -> dict[int, str]:
    """Find ambiguous starts without requiring an old study to be repaired in one edit."""
    oddball = project.settings.triggers.oddball_trigger_code
    # Malformed codes (notably True, which compares equal to 1) have their own
    # type error. Do not misreport one as a shared number.
    conflicts: dict[int, str] = {}
    old = None
    for code, owners in _start_code_owners(project).items():
        shares_oddball = type(oddball) is int and code == oddball
        if len(owners) == 1 and not shares_oddball:
            continue
        if previous is not None:
            if old is None:
                old = _start_code_owners(previous)
            if owners.keys() <= old.get(code, {}).keys() and (
                not shares_oddball or previous.settings.triggers.oddball_trigger_code == code
            ):
                continue
        labels = [f"“{name}”" for name in owners.values()]
        if shares_oddball:
            labels.append("oddball onset")
        names = ", ".join(labels[:-1]) + " and " + labels[-1]
        if any(key.startswith("catch:") for key in owners):
            advice = (
                "Use a distinct catch trigger code for each variant, separate from "
                "ordinary condition markers and oddball onset."
            )
        else:
            advice = "Choose a start code distinct from other conditions and oddball onset."
        conflicts[code] = f"Trigger code {code} is shared by {names}. {advice}"
    return conflicts


def require_available_codes(project: ProjectFile, previous: ProjectFile | None = None) -> None:
    conflicts = reserved_assignments(project)
    if conflicts and previous is not None:
        old = reserved_assignments(previous)
        conflicts = {key: code for key, code in conflicts.items() if old.get(key) != code}
    if len(conflicts) == 1:
        field, code = next(iter(conflicts.items()))
        raise ValueError(reserved_code_message(code, field))
    if conflicts:
        fields = ", ".join(f"{name} ({code})" for name, code in conflicts.items())
        raise ValueError(f"{RESERVED_CODE_MESSAGE} Change these assignments: {fields}.")
    if shared := start_code_conflicts(project, previous):
        raise ValueError(next(iter(shared.values())))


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
    if code != RESET_TRIGGER_CODE:
        raise ValueError(f"{label} trigger code must be 0.")
    return code
