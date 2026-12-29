"""Keep Toolbox analysis anchors and full Studio image evidence in a single handoff."""

from __future__ import annotations

from typing import Any

from fpvs_studio.core.trigger_codes import FIXATION_LEAD_IN

BASE_ONSET = "base_onset"
SUPPLEMENTAL_ONSETS = frozenset((BASE_ONSET, FIXATION_LEAD_IN))
IMAGE_MARKER_EVIDENCE = "image_marker_evidence"
ANALYSIS_VIEW = "condition_starts_and_oddballs"


def same_marker_data(expected: Any, actual: Any) -> bool:
    """Compare JSON markers without accepting False for frame 0 or 1.0 for code 1."""
    if type(expected) is not type(actual):
        return False
    if isinstance(expected, list):
        return len(expected) == len(actual) and all(
            same_marker_data(a, b) for a, b in zip(expected, actual, strict=True)
        )
    if isinstance(expected, dict):
        return expected.keys() == actual.keys() and all(
            same_marker_data(v, actual[k]) for k, v in expected.items()
        )
    return bool(expected == actual)


def _analysis_run_receipt(full: dict[str, Any]) -> dict[str, Any]:
    # Legacy readers require consecutive attempt indices within each analysis run.
    # The unprojected sender indices are retained in image_marker_evidence.
    attempts = [
        event for event in full["attempted_events"] if event["label"] not in SUPPLEMENTAL_ONSETS
    ]
    offset = attempts[0]["trigger_index"] if attempts else 0
    return {
        **full,
        "code_map": [
            entry for entry in full["code_map"] if entry["label"] not in SUPPLEMENTAL_ONSETS
        ],
        "planned_event_count": (
            full["planned_event_count"] - (len(full["attempted_events"]) - len(attempts))
        ),
        "attempted_events": [
            {**event, "trigger_index": offset + index} for index, event in enumerate(attempts)
        ],
    }


def project_completed_marker_evidence(payload: dict[str, Any]) -> None:
    """Write legacy analysis markers beside full versioned image marker evidence."""
    completed = payload["completed_session"]
    evidence = completed.get("acquisition_evidence")
    if evidence is not None:
        analysis_runs = evidence["runs"]
    else:
        analysis_runs = []
    for index, run in enumerate(completed["ordered_runs"]):
        full_plan = run["trigger_events"]
        labels = {event["label"] for event in full_plan}
        if labels.isdisjoint(SUPPLEMENTAL_ONSETS):
            continue
        extension = {
            "format_version": 2 if FIXATION_LEAD_IN in labels else 1,
            "analysis_view": ANALYSIS_VIEW,
            "trigger_events": full_plan,
        }
        if evidence is not None:
            extension["acquisition_run"] = analysis_runs[index]
            analysis_runs[index] = _analysis_run_receipt(analysis_runs[index])
        run[IMAGE_MARKER_EVIDENCE] = extension
        run["trigger_events"] = [
            event for event in full_plan if event["label"] not in SUPPLEMENTAL_ONSETS
        ]


def restore_completed_marker_evidence(payload: Any) -> Any:
    """Verify the analysis projection and return detached, original Studio evidence."""
    completed = payload.get("completed_session") if isinstance(payload, dict) else None
    ordered = completed.get("ordered_runs") if isinstance(completed, dict) else None
    if not isinstance(ordered, list) or not any(
        isinstance(run, dict) and IMAGE_MARKER_EVIDENCE in run for run in ordered
    ):
        return payload
    assert isinstance(completed, dict)
    restored_runs = []
    evidence = completed.get("acquisition_evidence")
    try:
        evidence_runs = list(evidence["runs"]) if evidence is not None else None
        for index, run in enumerate(ordered):
            if IMAGE_MARKER_EVIDENCE not in run:
                restored_runs.append(run)
                continue
            restored = dict(run)
            extension = restored.pop(IMAGE_MARKER_EVIDENCE)
            keys = {"format_version", "analysis_view", "trigger_events"}
            if evidence_runs is not None:
                keys.add("acquisition_run")
            if (not isinstance(extension, dict) or extension.keys() != keys
                    or type(extension["format_version"]) is not int
                    or extension["format_version"] not in (1, 2)
                    or extension["analysis_view"] != ANALYSIS_VIEW):
                raise ValueError("Unsupported image marker evidence.")
            full_plan = extension["trigger_events"]
            labels = (
                {event["label"] for event in full_plan} if isinstance(full_plan, list) else set()
            )
            required = FIXATION_LEAD_IN if extension["format_version"] == 2 else BASE_ONSET
            if required not in labels or (
                extension["format_version"] == 1 and FIXATION_LEAD_IN in labels
            ):
                raise ValueError("The image marker extension conflicts with its declared revision.")
            sparse_plan = [
                event for event in full_plan if event["label"] not in SUPPLEMENTAL_ONSETS
            ]
            if not same_marker_data(sparse_plan, run["trigger_events"]):
                raise ValueError(
                    "The image marker schedule conflicts with its analysis projection."
                )
            restored["trigger_events"] = full_plan
            if evidence_runs is not None:
                full_receipt = extension["acquisition_run"]
                if not same_marker_data(_analysis_run_receipt(full_receipt), evidence_runs[index]):
                    raise ValueError(
                        "The image marker receipt conflicts with its analysis projection."
                    )
                evidence_runs[index] = full_receipt
            restored_runs.append(restored)
    except (AttributeError, IndexError, KeyError, TypeError) as exc:
        raise ValueError("Malformed image marker evidence.") from exc
    result = {**completed, "ordered_runs": restored_runs}
    if evidence is not None and evidence_runs is not None:
        result["acquisition_evidence"] = {**evidence, "runs": evidence_runs}
    return {**payload, "completed_session": result}


def project_cohort_run_markers(run: dict[str, Any]) -> None:
    """Keep the complete coded recording evidence beside the legacy cohort fields."""
    attempts = run["attempted_markers"]
    planned = run.get("planned_markers")
    mapping = run["code_map"]
    labels = {entry["label"] for entry in mapping}
    if labels.isdisjoint(SUPPLEMENTAL_ONSETS):
        return
    extension = {
        "format_version": 2 if FIXATION_LEAD_IN in labels else 1,
        "analysis_view": ANALYSIS_VIEW,
        "code_map": mapping,
        "planned_event_count": run["planned_event_count"],
        "attempted_markers": attempts,
        "sent_events": run["sent_events"],
        "error_events": run["error_events"],
    }
    if planned is not None:
        extension["planned_markers"] = planned
        run["planned_markers"] = [
            marker for marker in planned if marker[2] not in SUPPLEMENTAL_ONSETS
        ]
        run["planned_event_count"] = len(run["planned_markers"])
    subset = [attempt for attempt in attempts if attempt[3] not in SUPPLEMENTAL_ONSETS]
    if planned is None:
        if run["planned_event_count"] == len(attempts):
            run["planned_event_count"] = len(subset)
        else:
            # An incomplete historical run may lack the full plan. Its sparse
            # planned count cannot be reconstructed from the attempted prefix.
            run.pop("planned_event_count")
    offset = subset[0][0] if subset else 0
    run["code_map"] = [
        entry for entry in mapping if entry["label"] not in SUPPLEMENTAL_ONSETS
    ]
    run["attempted_markers"] = [[offset + index, *row[1:]] for index, row in enumerate(subset)]
    run["sent_events"] = sum(row[5] == "sent" for row in subset)
    run["error_events"] = sum(row[5] == "error" for row in subset)
    run[IMAGE_MARKER_EVIDENCE] = extension
