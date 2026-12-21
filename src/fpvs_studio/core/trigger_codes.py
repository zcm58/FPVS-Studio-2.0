"""Shared acquisition trigger-code validation and assignment helpers."""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from fpvs_studio.core.enums import StimulusModality

if TYPE_CHECKING:
    from fpvs_studio.core.models import Condition, ProjectFile

MarkerMode = Literal["standard", "every_image"]

RESET_TRIGGER_CODE = 0
LOCKED_ODDBALL_TRIGGER_CODE = 55
EARLY_STOP_CODE = 58
LINKED_RESTART_CODE = 59
FIXATION_LEAD_IN = "fixation_lead_in"
DETECTION_CONDITION_LEAD_IN = "detection_condition_start"
DETECTION_TRIAL_START = "detection_trial_start"
DETECTION_BASE_ONSET = "detection_base_onset"
DETECTION_NEUTRAL_ONSET = "detection_neutral_onset"
DETECTION_IMAGE_MARKERS = (DETECTION_TRIAL_START, DETECTION_BASE_ONSET, DETECTION_NEUTRAL_ONSET)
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
    check("Fixation lead-in", project.settings.triggers.fixation_lead_in_code)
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


def supports_every_image_markers(project: ProjectFile, condition: Condition) -> bool:
    """Return whether the condition uses the standard FPVS image stream."""
    from fpvs_studio.core.masking import condition_masking

    if (condition.attentional_blink is not None or condition.special_condition is not None
            or condition.masking_catch or condition_masking(project, condition) is not None):
        return False
    references = {condition.base_stimulus_set_id, condition.oddball_stimulus_set_id}
    return {
        stimulus_set.set_id for stimulus_set in project.stimulus_sets
        if stimulus_set.set_id in references and stimulus_set.modality == StimulusModality.IMAGE
    } == references


def _event_marker_owners(
    project: ProjectFile, *, omit_detection_for: str | None = None,
) -> dict[int, dict[str, str]]:
    owners = {
        code: {key: f"the start of “{name}”" for key, name in starts.items()}
        for code, starts in _start_code_owners(project).items()
    }

    def claim(code: int | None, identity: str, label: str) -> None:
        if code is not None:
            owners.setdefault(code, {})[identity] = label

    triggers = project.settings.triggers
    claim(triggers.oddball_trigger_code, "oddball", "oddball onset")
    claim(triggers.fixation_lead_in_code, FIXATION_LEAD_IN, "fixation lead-in")
    for condition in project.conditions:
        if (triggers.marker_mode == "every_image" and condition.base_trigger_code is not None
                and supports_every_image_markers(project, condition)):
            claim(condition.base_trigger_code, f"base:{condition.condition_id}",
                  f"base images in “{condition.name}”")
        recipe = condition.special_condition
        markers = (
            recipe.event_markers
            if recipe and condition.condition_id != omit_detection_for else None
        )
        if markers is not None:
            for role, code, label in zip(
                DETECTION_IMAGE_MARKERS, markers.codes,
                ("trial start", "base image", "matched neutral image"), strict=True,
            ):
                claim(code, f"{role}:{condition.condition_id}", f'{label} in “{condition.name}”')
        if blink := condition.attentional_blink:
            claim(blink.t2_trigger_code, "t2", "T2 onset")
            claim(getattr(blink, "distractor_trigger_code", None), "distractor", "distractor onset")
    for modifier in project.condition_modifiers:
        if modifier.masking is not None and (events := modifier.masking.event_triggers):
            claim(events.mask_onset_code, "mask", "mask onset")
            claim(events.catch_slot_onset_code, "catch_slot", "catch-slot onset")
    return owners


def assigned_event_marker_codes(
    project: ProjectFile, *, omit_detection_for: str | None = None,
) -> set[int]:
    """Return bytes unavailable for a new or edited role in this project."""
    unbound_catch_codes = {
        modifier.masking.catch_trial.trigger_code
        for modifier in project.condition_modifiers
        if modifier.masking is not None and modifier.masking.catch_trial is not None
    }
    owners = _event_marker_owners(project, omit_detection_for=omit_detection_for)
    return set(RESERVED_TRIGGER_CODES) | owners.keys() | unbound_catch_codes


def event_marker_assignment_error(
    project: ProjectFile, *, previous: ProjectFile | None = None,
) -> str:
    """Report the first reserved, shared or incomplete assignment in the marker map.

    Ordinary project drafts may gain a condition before its base marker is
    assigned. Applying the marker editor or compiling requires a complete map.
    """
    settings = project.settings.triggers
    if settings.marker_mode not in ("standard", "every_image"):
        return "Select a valid event marker mode."
    try:
        validate_oddball_trigger_code_policy(
            settings.oddball_trigger_code,
            allow_nonstandard=settings.allow_nonstandard_oddball_trigger_code,
        )
    except (TypeError, ValueError) as exc:
        return str(exc)

    owners = _event_marker_owners(project)
    old_owners = _event_marker_owners(previous) if previous is not None else {}
    for code, by_role in owners.items():
        if type(code) is not int or not 1 <= code <= 255:
            return "Enter a whole-number event marker code from 1 to 255."
        previous_roles = old_owners.get(code, {}).keys()
        for owner, label in by_role.items():
            if (is_reserved_assignment(code, oddball=owner == "oddball")
                    and owner not in previous_roles):
                return reserved_code_message(code, label)
        if len(by_role) > 1 and not by_role.keys() <= previous_roles:
            labels = list(by_role.values())
            roles = ", ".join(labels[:-1]) + " and " + labels[-1]
            return f"Trigger code {code} is shared by {roles}. Choose distinct codes."

    if settings.marker_mode != "every_image":
        return ""
    eligible = [condition for condition in project.conditions
                if supports_every_image_markers(project, condition)]
    if previous is None:
        if not eligible:
            return "Every image requires at least one standard FPVS image condition."
        for condition in eligible:
            if condition.base_trigger_code is None:
                return f"Choose a base image code for “{condition.name}”."
    if eligible and project.settings.protocol.oddball_every_n < 2:
        return (
            "Every image requires an oddball interval of at least 2 so the first image "
            "can mark the condition start."
        )
    return ""


def has_detection_markers(project: ProjectFile) -> bool:
    return any(
        condition.special_condition is not None
        and condition.special_condition.event_markers is not None
        for condition in project.conditions
    )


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
    if (previous is not None or project.settings.triggers.marker_mode != "standard"
            or project.settings.triggers.fixation_lead_in_code is not None
            or has_detection_markers(project)):
        if error := event_marker_assignment_error(project, previous=previous):
            raise ValueError(error)


def validate_trigger_frame_index(frame_index: int, label: str) -> None:
    """Validate marker coordinates relative to stimulus stream frame zero."""
    if label == FIXATION_LEAD_IN:
        if frame_index >= 0:
            raise ValueError("A fixation lead-in marker must precede stimulus frame zero.")
    elif label == DETECTION_CONDITION_LEAD_IN:
        if frame_index >= 0:
            raise ValueError("The Detection condition lead-in must precede stimulus frame zero.")
    elif frame_index < 0 and (frame_index != -1 or label != "condition_start"):
        raise ValueError("Only condition_start may use pre-stream marker frame -1.")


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
