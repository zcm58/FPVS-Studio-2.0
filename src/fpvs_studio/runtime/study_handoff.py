"""One local Toolbox handoff built from the recorded evidence for the study."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from contextlib import nullcontext
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
from itertools import islice
from pathlib import Path
from typing import Any
from uuid import UUID

from fpvs_studio import __version__
from fpvs_studio.core.execution import AcquisitionEvidence
from fpvs_studio.core.marker_handoff import project_cohort_run_markers, same_marker_data
from fpvs_studio.core.paths import project_json_path, resolve_project_relative_path
from fpvs_studio.core.project_config_models import ProjectConfigFile
from fpvs_studio.core.project_config_storage import (
    read_retained_acquisition,
    read_retained_session_config,
    read_study_record,
    toolbox_electrode_snapshot,
)
from fpvs_studio.core.run_spec import RunSpec
from fpvs_studio.core.serialization import (
    atomic_text_write,
    load_project_file,
    replace_file_atomically,
    staged_text_write,
)
from fpvs_studio.core.session_plan import SessionPlan
from fpvs_studio.core.study_lifecycle import get_study, study_transaction
from fpvs_studio.core.study_visit_versions import (
    VisitVersionDecision,
    latest_visit_version_decisions,
    read_visit_version_decisions,
    record_visit_version_decisions,
)
from fpvs_studio.core.trigger_codes import FIXATION_LEAD_IN
from fpvs_studio.runtime.condition_recovery import StudyRunProgress, study_run_progress
from fpvs_studio.runtime.participant_history import _iter_session_history_summaries
from fpvs_studio.runtime.reporting_lock import project_reporting_lock


def _canonical_bytes(value: object) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def _digest(value: object) -> str:
    if not isinstance(value, list):
        return hashlib.sha256(_canonical_bytes(value)).hexdigest()
    # Feed the same compact JSON array to SHA-256 one visit at a time.
    digest = hashlib.sha256(b"[")
    for index, item in enumerate(value):
        if index:
            digest.update(b",")
        digest.update(_canonical_bytes(item))
    digest.update(b"]")
    return digest.hexdigest()


def _setup(config: ProjectConfigFile) -> dict[str, Any]:
    """Retain the scientific setup consumed by Toolbox, omitting assets and free text."""
    return config.model_dump(
        mode="json",
        exclude_none=True,
        include={
            "format": True,
            "format_version": True,
            "experiment_category": True,
            "project": {"project_id", "name"},
            "producer": {"application", "version"},
            "protocol": True,
            "condition_defaults": True,
            "conditions": {
                "__all__": {
                    "condition_id",
                    "name",
                    "trigger_code",
                    "base_hz",
                    "sequence_count",
                    "oddball_cycle_repeats_per_sequence",
                    "stream_duration_seconds",
                    "presentation_count",
                    "duty_cycle_mode",
                    "attentional_blink",
                    "masking_catch",
                }
            },
            "condition_modifiers": {"__all__": {"masking"}},
            "triggers": {"oddball_trigger_code"},
            "toolbox": {
                "event_map",
                "oddball_trigger_code",
                "image_markers",
                "experiment_id",
                "experiment_version",
                "protocol_sha256",
                "study_id",
            },
        },
    ) | {"kind": "setup"}


def _is_root_session(session_id: str | None) -> bool:
    # Standalone reruns have no retained link to the recording being repeated.
    return bool(session_id and not session_id.startswith(("continuation-", "recovery-")))


def capture_study_run(
    root: Path,
    evidence: AcquisitionEvidence,
    specs: Sequence[RunSpec],
    config: ProjectConfigFile | None,
    options: Mapping[str, object],
    removed_electrodes: tuple[str, ...] | None,
    *,
    session_plan: SessionPlan | None = None,
) -> None:
    """Freeze the effective settings before presentation, including incomplete visits."""
    if not evidence.session_id or evidence.recording.effective_backend == "null":
        return
    from fpvs_studio.core.study_lifecycle import get_study

    study_id = get_study(root).study_id if project_json_path(root).is_file() else None
    if options.get("studio_study_id") not in (None, study_id):
        raise ValueError("Launch study identity does not match the active Studio project.")
    version = options.get("studio_protocol_version_id")
    presentation_numbers: dict[str, int] = {}
    if session_plan is not None:
        fallback_to_order = _is_root_session(session_plan.session_id)
        occurrences: Counter[str] = Counter()
        for entry in session_plan.ordered_entries():
            occurrences[entry.condition_id] += 1
            if entry.condition_presentation_index is not None:
                presentation_numbers[entry.run_id] = entry.condition_presentation_index
            elif fallback_to_order:
                presentation_numbers[entry.run_id] = occurrences[entry.condition_id]
    payload = {
        "format_version": 1,
        "study_id": study_id,
        "execution_id": evidence.execution_id,
        "project_id": evidence.project_id,
        "participant_number": evidence.participant_number,
        "session_id": evidence.session_id,
        "participant_session_number": evidence.participant_session_number,
        "protocol_version_id": str(UUID(str(version))) if version else None,
        "protocol_change_reason": options.get("studio_protocol_change_reason"),
        "manual_removed_electrodes": removed_electrodes,
        "setup": _setup(config) if config else None,
        "display": config.display.model_dump(mode="json") if config else None,
        "compiled_runs": [
            {
                "run_id": spec.run_id,
                "condition_id": spec.condition.condition_id,
                **({"presentation_number": presentation_numbers[spec.run_id]}
                   if spec.run_id in presentation_numbers else {}),
                "display": spec.display.model_dump(mode="json"),
                **({"pre_stream_fixation_frames": spec.pre_stream_fixation_frames}
                   if spec.fixation_lead_in_marker is not None else {}),
                "random_seed": spec.random_seed,
                "randomization": spec.randomization.model_dump(mode="json")
                if spec.randomization
                else None,
                "planned_markers": [[e.frame_index, e.code, e.label] for e in spec.trigger_events],
            }
            for spec in specs
        ],
    }
    if evidence.recording.electrode_montage is not None:
        payload["recording"] = evidence.recording.model_dump(
            mode="json", include={"selected_backend", "electrode_montage"},
        )
    path = resolve_project_relative_path(
        root,
        f"logs/acquisition/{evidence.execution_id}.study-run-v1.json",
    )
    if path.exists():
        raise ValueError(f"Study execution settings already exist for {evidence.execution_id}.")
    atomic_text_write(path, json.dumps(payload, allow_nan=False, ensure_ascii=False))


def _local_files(root: Path, directory: str, pattern: str) -> list[Path]:
    folder = resolve_project_relative_path(root, directory)
    return [
        resolve_project_relative_path(root, f"{directory}/{p.name}")
        for p in sorted(folder.glob(pattern))
    ]


def _visit_from_acquisition(evidence: AcquisitionEvidence) -> dict[str, Any]:
    recording = evidence.recording.model_dump(mode="json", exclude={"recording_association"})
    return {
        "visit_id": evidence.execution_id,
        "execution_id": evidence.execution_id,
        "session_id": evidence.session_id,
        "participant_number": evidence.participant_number,
        "participant_session_number": evidence.participant_session_number,
        "state": evidence.state,
        **({"session_markers": [
            marker.model_dump(mode="json", exclude_none=True) for marker in evidence.session_markers
        ]} if evidence.session_markers else {}),
        "recording": recording,
        "protocol_version_id": None,
        "protocol_change_reason": None,
        "setup_id": None,
        "display": None,
        "compiled_refresh_hz": None,
        "manual_removed_electrodes": None,
        "issues": [],
        "runs": [
            {
                "run_id": run.run_id,
                "condition_id": run.condition_id,
                "condition_name": run.condition_name,
                "state": run.state,
                "code_map": [entry.model_dump(mode="json") for entry in run.code_map],
                "planned_event_count": run.planned_event_count,
                "completed_frames": run.completed_frames,
                "sent_events": sum(event.status == "sent" for event in run.attempted_events),
                "error_events": sum(event.status == "error" for event in run.attempted_events),
                "attempted_markers": [
                    [e.trigger_index, e.frame_index, e.code, e.label, e.time_s, e.status]
                    for e in run.attempted_events
                ],
            }
            for run in evidence.runs
        ],
    }


def _identity(record: Mapping[str, Any]) -> tuple[Any, ...]:
    return tuple(
        record.get(key)
        for key in ("participant_number", "participant_session_number", "session_id")
    )


def _add_history(
    visits: dict[str, dict[str, Any]],
    identities: Counter[tuple[Any, ...]],
    record: Mapping[str, Any],
    source_key: str,
) -> None:
    identity = _identity(record)
    pid, number, session = identity
    if not pid or pid in {"0", "00"} or record.get("test_mode") or record.get("pilot_mode"):
        return
    execution_id = record.get("execution_id")
    key = execution_id or "historical-" + _digest(
        [pid, number, session, None if number else source_key]
    )
    if execution_id and key in visits:
        if _identity(visits[key]) != identity:
            raise ValueError(f"Participant results disagree with execution {key}.")
        version = record.get("protocol_version_id")
        if version and visits[key]["protocol_version_id"] not in (None, version):
            raise ValueError(f"Participant and acquisition protocol versions disagree for {key}.")
        if version:
            visits[key]["protocol_version_id"] = str(UUID(version))
            if visits[key]["setup_id"] and "missing_as_run_protocol" in visits[key]["issues"]:
                visits[key]["issues"].remove("missing_as_run_protocol")
        return
    if not execution_id and number and identities[identity]:
        return
    if key in visits:
        identities[_identity(visits[key])] -= 1
    visits[key] = {
        "visit_id": key,
        "execution_id": execution_id,
        "participant_number": pid,
        "participant_session_number": number,
        "session_id": session,
        "state": "aborted" if record.get("session_aborted") else "historical",
        "recording": None,
        "protocol_version_id": record.get("protocol_version_id"),
        "protocol_change_reason": None,
        "setup_id": None,
        "display": None,
        "compiled_refresh_hz": None,
        "runs": [],
        "manual_removed_electrodes": (record.get("participant_metadata") or {}).get(
            "manual_removed_electrodes"
        ),
        "issues": ["missing_acquisition_evidence", "missing_as_run_protocol"],
    }
    identities[identity] += 1


def _retry_plan(run: dict[str, Any], conflict: str) -> dict[str, Any]:
    """Keep immutable observations separate from a retry's playback and send results."""
    plan = {
        key: run[key] for key in (
            "run_id", "condition_id", "condition_name", "presentation_number",
            "random_seed", "randomization", "display", "pre_stream_fixation_frames",
        ) if key in run
    }
    full = run.get("image_marker_evidence", run)
    if full is not run and "planned_markers" in run:
        plan["analysis_markers"] = run["planned_markers"]
    # The acquisition receipt survives a missing prelaunch snapshot. An
    # empty historical summary cannot establish a count or a code map.
    mapping = full.get("code_map")
    if "planned_event_count" in full and (full["planned_event_count"] or mapping):
        plan["planned_event_count"] = full["planned_event_count"]
    if mapping:
        plan["code_map"] = {
            ("oddball_onset" if m["label"] == "oddball" else m["label"]): m["code"]
            for m in mapping
        }
        if len(plan["code_map"]) != len(mapping):
            raise ValueError("Duplicate role in the retained Studio marker map.")
    # A schedule and a receipt can survive in different visits. Compare their
    # shared facts here only, without backfilling either exported record.
    if "planned_markers" in full:
        markers = full["planned_markers"]
        if not isinstance(markers, list) or (
            plan.get("planned_event_count", len(markers)) != len(markers)
        ):
            raise ValueError(conflict)
        codes: dict[str, int] = {}
        for marker in markers:
            if (not isinstance(marker, list) or len(marker) != 3 or type(marker[0]) is not int
                    or type(marker[1]) is not int or not isinstance(marker[2], str)):
                raise ValueError(conflict)
            _, code, label = marker
            if codes.setdefault(label, code) != code:
                raise ValueError(conflict)
        if plan.get("code_map", codes) != codes:
            raise ValueError(conflict)
        plan.update(planned_markers=markers, planned_event_count=len(markers), code_map=codes)
    return plan


def _check_continuation(
    visit: dict[str, Any], parent: dict[str, Any], previous: StudyRunProgress | None,
    retained: dict[str, tuple[str | None, list[dict[str, Any]]]],
) -> tuple[str | None, list[dict[str, Any]]]:
    """Check the remaining schedule against the latest known facts for each occurrence."""
    before, after = parent["participant_session_number"], visit["participant_session_number"]
    protocol, plans = retained.pop(parent["visit_id"], (parent["protocol_version_id"], []))
    conflict = (
        f"Continuation {visit['visit_id']} conflicts with parent visit history "
        f"through {parent['visit_id']}."
    )
    if (
        parent["state"] == "completed" or parent["visit_id"] == visit["visit_id"]
        or parent["participant_number"] != visit["participant_number"]
        or (before is not None and after is not None and before >= after)
        or (protocol and visit["protocol_version_id"] and protocol != visit["protocol_version_id"])
    ):
        raise ValueError(conflict)
    protocol = protocol or visit["protocol_version_id"]
    if visit["recording"] is None or (parent["recording"] is None and not plans):
        # Participant history preserves the link but cannot tell us how far
        # playback got. Carry only the last known unconfirmed suffix.
        start = previous.restart_offset if previous else None
        known = plans or [_retry_plan(run, conflict) for run in parent["runs"]]
        return protocol, known[start:]
    offset = len(plans or parent["runs"]) - len(visit["runs"])
    if (
        offset < 0
        or (previous and previous.restart_offset is not None and previous.restart_offset != offset)
        or any(r["state"] != "completed" for r in parent["runs"][:offset])
    ):
        raise ValueError(conflict)
    remaining = []
    for index, run in enumerate(visit["runs"], offset):
        earlier = plans[index] if plans else _retry_plan(parent["runs"][index], conflict)
        retry = _retry_plan(run, conflict)
        if any(
            # _retry_plan has checked every marker's scalar types.
            earlier[key] != retry[key] if key == "planned_markers"
            else not same_marker_data(earlier[key], retry[key])
            for key in earlier.keys() & retry.keys()
        ):
            raise ValueError(conflict)
        remaining.append(earlier | retry)
    # Comparison only. Never add missing observations to the exported visit.
    return protocol, remaining


def _annotate_run_occurrences(
    visits: Mapping[str, dict[str, Any]], progress: Mapping[str, StudyRunProgress],
) -> None:
    """Project confirmed condition completion and count attempts within each restart chain."""
    retained: dict[str, tuple[str | None, list[dict[str, Any]]]] = {}
    verified_roots: dict[str, str] = {}
    attempt_counts: Counter[tuple[str, str]] = Counter()
    # Copied records may lack visit numbers. Follow explicit retained links,
    # without reordering the roster or inferring a missing parent.
    parents: dict[str, str] = {}
    claimed: set[str] = set()
    for key, visit in visits.items():
        match = re.fullmatch(r"continuation-([0-9a-f]{32})-[0-9a-f]{32}", visit["session_id"] or "")
        if not match:
            continue
        if match[1] in claimed:
            raise ValueError(
                f"Continuation {key} conflicts with parent visit history. "
                f"Visit {match[1]} has multiple continuations."
            )
        claimed.add(match[1])
        if match[1] in visits:
            parents[key] = match[1]
    order = list(visits)
    if parents:
        graph = {key: (parents[key],) if key in parents else () for key in visits}
        try:
            order = list(TopologicalSorter(graph).static_order())
        except CycleError as exc:
            raise ValueError("Circular continuation conflicts with parent visit history.") from exc
    for key in order:
        visit = visits[key]
        record = progress.get(key)
        completed_visit = "incomplete_or_unverified_completion" not in visit["issues"]
        if key in parents:
            source_id = parents[key]
            plans = _check_continuation(visit, visits[source_id], progress.get(source_id), retained)
            if key in claimed:
                retained[key] = plans
        if record and record.continuation:
            link = record.continuation
            parent = visits.get(link.parent_execution_id)
            previous = progress.get(link.parent_execution_id)
            if (
                parent and previous and previous.restart_offset is not None
                and verified_roots.get(link.parent_execution_id) == link.root_execution_id
                and parent["participant_session_number"] == link.parent_visit
                and link.parent_visit < (visit["participant_session_number"] or 0)
                and link.original_offset == previous.restart_offset + (
                    previous.continuation.original_offset if previous.continuation else 0
                )
            ):
                verified_roots[key] = link.root_execution_id
                for run, earlier in zip(
                    visit["runs"], parent["runs"][previous.restart_offset:], strict=True,
                ):
                    if "presentation_number" in earlier:
                        run["presentation_number"] = earlier["presentation_number"]
        elif _is_root_session(visit["session_id"]) and (record or completed_visit):
            if record:
                verified_roots[key] = key
            presentations: Counter[str] = Counter()
            for run in visit["runs"]:
                condition_id = run["condition_id"]
                presentations[condition_id] += 1
                run.setdefault("presentation_number", presentations[condition_id])

        root = verified_roots.get(key)
        for run in visit["runs"]:
            run_id, state = run["run_id"], run["state"]
            if record and run_id in record.started_run_ids:
                if root is not None:
                    attempt = root, run_id
                    attempt_counts[attempt] += 1
                    run["attempt_number"] = attempt_counts[attempt]
                if state == "completed" and run_id in record.completed_run_ids:
                    run["completion_status"] = "completed"
                elif record.ended or state in {"aborted", "interrupted"}:
                    run["completion_status"] = "interrupted"
            elif state == "not_started":
                run["completion_status"] = "not_started"
            elif state in {"aborted", "interrupted"}:
                run["completion_status"] = "interrupted"
            elif state == "completed" and completed_visit:
                run["completion_status"] = "completed"


def _build_study_evidence(
    project_root: Path, *, include_occurrence_progress: bool = True,
    reporting_lock_held: bool = False,
) -> dict[str, Any]:
    from fpvs_studio.data_sharing.library_scope import verified_handoff_scope

    root = Path(project_root)
    study = get_study(root)
    project = load_project_file(project_json_path(root))
    project_id = project.meta.project_id
    visits: dict[str, dict[str, Any]] = {}
    setups: dict[str, dict[str, Any]] = {}
    progress: dict[str, StudyRunProgress] = {}
    tests_and_pilots: set[tuple[Any, ...]] = set()
    excluded_executions: set[str] = set()
    directory = "logs/acquisition"
    with nullcontext() if reporting_lock_held else project_reporting_lock(root):
        configs = {
            path.name.removesuffix("-completed.fpvsconfig"): path
            for path in _local_files(root, directory, "*-completed.fpvsconfig")
        }
        for path in _local_files(root, directory, "*.study-session-v1.json"):
            key = path.name.removesuffix(".study-session-v1.json")
            if key in configs:
                raise ValueError(f"Conflicting completed session receipts for {key}.")
            configs[key] = path
        acquisitions = {
            path.name.removesuffix(".acquisition-v1.json"): path
            for path in _local_files(root, directory, "*.acquisition-v1.json")
        }
        snapshots = {
            path.name.removesuffix(".study-run-v1.json"): path
            for path in _local_files(root, directory, "*.study-run-v1.json")
        }
        for key in sorted(configs.keys() | acquisitions.keys() | snapshots.keys()):
            config = (
                read_retained_session_config(configs[key], project_id) if key in configs else None
            )
            completed = config.completed_session if config else None
            archived = completed.acquisition_evidence if completed else None
            # Compact receipts already read and validated this acquisition file.
            # Only a standalone completed config has a second copy to reconcile.
            evidence = (
                read_retained_acquisition(acquisitions[key], archived)
                if key in acquisitions and (config is None or configs[key].suffix == ".fpvsconfig")
                else archived
            )
            if (
                evidence is None
                or evidence.project_id != project_id
                or evidence.execution_id != key
            ):
                raise ValueError(
                    f"Study evidence for {key} has a missing or conflicting execution identity."
                )
            if evidence.recording.effective_backend == "null" or evidence.participant_number in {
                "0",
                "00",
            }:
                excluded_executions.add(key)
                tests_and_pilots.add(
                    (
                        evidence.participant_number,
                        evidence.participant_session_number,
                        evidence.session_id,
                    )
                )
                continue
            if evidence.session_id is None:
                continue  # A single-condition diagnostic has no research visit.
            if archived is None:
                evidence.check_trigger_transport()
            visit = _visit_from_acquisition(evidence)
            setup = _setup(config) if config else None
            if config and completed:
                visit.update(
                    display=config.display.model_dump(mode="json"),
                    compiled_refresh_hz=completed.refresh_hz,
                    manual_removed_electrodes=completed.manual_removed_electrodes,
                    session_randomization=completed.model_dump(
                        mode="json",
                        include={
                            "session_seed",
                            "randomization_mode",
                            "randomization_modes",
                            "randomization_seeds",
                            "randomization_algorithm_version",
                            "ordering_policy",
                            "block_orders",
                        },
                    ),
                )
                for run, entry in zip(visit["runs"], completed.ordered_runs, strict=True):
                    run.update(
                        random_seed=entry.random_seed,
                        randomization=entry.randomization.model_dump(mode="json")
                        if entry.randomization
                        else None,
                        planned_markers=[
                            [e.frame_index, e.code, e.label] for e in entry.trigger_events
                        ],
                    )
            if key in snapshots:
                snapshot = read_study_record(snapshots[key])
                recording = evidence.recording
                declared_cap = (
                    recording.model_dump(
                        mode="json", include={"selected_backend", "electrode_montage"},
                    )
                    if recording.electrode_montage is not None else None
                )
                if (
                    type(snapshot.get("format_version")) is not int
                    or snapshot["format_version"] != 1
                    or snapshot["project_id"] != project_id
                    or snapshot["execution_id"] != key
                    or _identity(snapshot) != _identity(visit)
                    or snapshot.get("study_id") not in (None, study.study_id)
                    or snapshot.get("recording") != declared_cap
                    or (setup is not None and setup != snapshot["setup"])
                    or (completed is not None
                        and "manual_removed_electrodes" in completed.model_fields_set
                        and "manual_removed_electrodes" in snapshot
                        and completed.manual_removed_electrodes
                        != toolbox_electrode_snapshot(snapshot["manual_removed_electrodes"]))
                ):
                    raise ValueError(f"As-run settings conflict with the retained visit {key}.")
                setup = snapshot["setup"]
                compiled = snapshot["compiled_runs"]
                if [(r["run_id"], r["condition_id"]) for r in compiled] != [
                    (r["run_id"], r["condition_id"]) for r in visit["runs"]
                ]:
                    raise ValueError(f"As-run condition order conflicts with execution {key}.")
                for run, entry in zip(visit["runs"], compiled, strict=True):
                    if completed:
                        total = entry["display"]["total_frames"]
                        if type(total) is not int or total <= 0 or (
                            run["completed_frames"] is not None and total != run["completed_frames"]
                        ) or any(marker[0] >= total for marker in run["planned_markers"]):
                            raise ValueError(
                                f"Compiled frame count conflicts with completion for {key}."
                            )
                        # Equality with the validated triples checks shape and labels.
                        # JSON booleans and floats can still compare equal to integers.
                        plan = entry["planned_markers"]
                        if plan != run["planned_markers"] or any(
                            type(frame) is not int or type(code) is not int
                            for frame, code, _ in plan
                        ):
                            raise ValueError(
                                f"The marker schedules disagree for run {run['run_id']}."
                            )
                    if "pre_stream_fixation_frames" in entry:
                        frames = entry["pre_stream_fixation_frames"]
                        plan = entry["planned_markers"]
                        if (type(frames) is not int or frames <= 0 or not plan
                                or plan[0][0] != -frames or plan[0][2] != FIXATION_LEAD_IN):
                            raise ValueError(f"Recorded fixation lead-in conflicts for {key}.")
                        run["pre_stream_fixation_frames"] = frames
                    presentation = entry.get("presentation_number")
                    if completed and (
                        type(entry["random_seed"]) is not int
                        or run["random_seed"] != entry["random_seed"]
                        or (run["randomization"] is not None
                            and not same_marker_data(run["randomization"], entry["randomization"]))
                        or (presentation is not None and (
                            type(presentation) is not int or presentation < 1
                            or (run["randomization"] is not None and presentation
                                != run["randomization"]["condition_presentation_index"])
                        ))
                        or completed.refresh_hz != entry["display"]["refresh_hz"]
                    ):
                        raise ValueError(f"Prelaunch timing or randomization conflicts for {key}.")
                    run.update(
                        {
                            field: entry[field]
                            for field in (
                                "display",
                                "random_seed",
                                "randomization",
                                "planned_markers",
                            )
                        }
                    )
                    if include_occurrence_progress:
                        if type(presentation) is int and presentation > 0:
                            run["presentation_number"] = presentation
                refresh = {r["display"]["refresh_hz"] for r in compiled}
                visit.update(
                    {
                        field: snapshot[field]
                        for field in (
                            "protocol_version_id",
                            "protocol_change_reason",
                            "display",
                            "manual_removed_electrodes",
                        )
                    }
                )
                if len(refresh) == 1:
                    visit["compiled_refresh_hz"] = refresh.pop()
            for run in visit["runs"]:
                project_cohort_run_markers(run)
            if setup is not None:
                visit["setup_id"] = _digest(setup)
                setups[visit["setup_id"]] = setup
            if evidence.state != "completed" or evidence.export_error or not completed:
                visit["issues"].append("incomplete_or_unverified_completion")
            if not setup or not visit["protocol_version_id"]:
                visit["issues"].append("missing_as_run_protocol")
            visits[key] = visit
            if include_occurrence_progress:
                run_progress = study_run_progress(root, evidence)
                if run_progress is not None:
                    progress[key] = run_progress
        identities = Counter(_identity(visit) for visit in visits.values())
        for path in _local_files(root, "logs/.participant-results", "*.json"):
            record = read_study_record(path)
            if (type(record.get("schema_version")) is not int or record["schema_version"] != 1
                    or record.get("project_id") != project_id):
                raise ValueError(f"Invalid participant results identity or version in {path.name}.")
            if record.get("test_mode") or record.get("pilot_mode"):
                tests_and_pilots.add(_identity(record))
                if record.get("execution_id"):
                    excluded_executions.add(record["execution_id"])
            else:
                _add_history(visits, identities, record, path.name)
        timing_violations: set[tuple[str | None, int | None, str]] = set()
        for label, summary in _iter_session_history_summaries(
            root, strict=True, timing_violations=timing_violations,
        ):
            if summary.project_id and summary.project_id != project_id:
                raise ValueError("Participant session history belongs to a different project.")
            metadata = summary.runtime_metadata
            if metadata and (metadata.test_mode or metadata.pilot_mode):
                tests_and_pilots.add(
                    (
                        summary.participant_number,
                        summary.participant_session_number,
                        summary.session_id,
                    )
                )
            if (
                summary.participant_number,
                summary.participant_session_number,
                summary.session_id,
            ) in tests_and_pilots:
                continue
            _add_history(
                visits,
                identities,
                {
                    "participant_number": summary.participant_number,
                    "session_id": summary.session_id,
                    "participant_session_number": summary.participant_session_number,
                    "session_aborted": summary.aborted,
                    "test_mode": metadata and metadata.test_mode,
                    "pilot_mode": metadata and metadata.pilot_mode,
                },
                label + str(summary.started_at),
            )
    roster = []
    for key, visit in sorted(visits.items()):
        if key in excluded_executions:
            if visit["recording"] is not None:
                raise ValueError(f"Research recording and Test/Pilot flags conflict for {key}.")
            continue
        # Legacy history may only have the participant/session tuple. An identified
        # research execution can legitimately reuse the tuple from a rehearsal.
        if visit["recording"] is None and _identity(visit) in tests_and_pilots:
            continue
        identity = _identity(visit)
        if visit["state"] == "completed" and identity in timing_violations:
            if identities[identity] != 1 or identity in tests_and_pilots:
                raise ValueError(f"Strict timing history is ambiguous for visit {key}.")
            visit["issues"].append("timing_qc_strict_violation")
        visit["manual_removed_electrodes"] = toolbox_electrode_snapshot(
            visit["manual_removed_electrodes"]
        )
        roster.append(visit)
    if include_occurrence_progress:
        _annotate_run_occurrences(
            {v["execution_id"]: v for v in roster if v["execution_id"]}, progress,
        )
    used_setups = {visit["setup_id"] for visit in roster}
    setups = {key: value for key, value in setups.items() if key in used_setups}
    captured_scopes = [setups.get(visit["setup_id"], {}).get("toolbox") for visit in roster]
    website = verified_handoff_scope(root, project, captured_scopes)
    return {
        **({"website_study": website} if website else {}),
        "format": "fpvs-study-handoff",
        "format_version": 1,
        "study_id": study.study_id,
        "project_id": project_id,
        "project_title": project.meta.name,
        "producer": {"application": "FPVS Studio", "version": __version__},
        "collection_complete": study.collection_complete,
        "setups": setups,
        "visits": roster,
    }


@dataclass(frozen=True)
class ReviewableVisitVersion:
    visit_id: str
    participant_number: str
    visit_number: int | None
    session_id: str | None
    decision: VisitVersionDecision | None


def reviewable_visit_versions(project_root: Path) -> list[ReviewableVisitVersion]:
    evidence = _build_study_evidence(project_root, include_occurrence_progress=False)
    decisions = read_visit_version_decisions(project_root)
    return [
        ReviewableVisitVersion(
            visit["visit_id"], visit["participant_number"], visit["participant_session_number"],
            visit["session_id"], decisions.get(visit["visit_id"]),
        )
        for visit in evidence["visits"] if not visit["protocol_version_id"]
    ]


def decide_visit_version(
    project_root: Path, visit_id: str, version_id: str | None, reason: str, *,
    expected_decision_id: int | None,
) -> VisitVersionDecision:
    return decide_visit_versions(
        project_root, {visit_id: expected_decision_id}, version_id, reason,
    )[visit_id]


def decide_visit_versions(
    project_root: Path, expected_decisions: Mapping[str, int | None],
    version_id: str | None, reason: str,
) -> dict[str, VisitVersionDecision]:
    if not expected_decisions:
        raise ValueError("Select at least one visit.")
    evidence = _build_study_evidence(project_root, include_occurrence_progress=False)
    eligible = {
        visit["visit_id"] for visit in evidence["visits"] if not visit["protocol_version_id"]
    }
    if not eligible.issuperset(expected_decisions):
        raise ValueError("A selected visit is no longer eligible. Reopen Review visits.")
    return record_visit_version_decisions(project_root, expected_decisions, version_id, reason)


def _annotate_roster(
    handoff: dict[str, Any], decisions: Mapping[str, VisitVersionDecision],
) -> dict[str, Any]:
    for visit in handoff["visits"]:
        decision = decisions.get(visit["visit_id"])
        if not visit["protocol_version_id"] and decision and (annotation := decision.annotation()):
            visit["manual_version_assignment"] = annotation
    handoff["roster_revision"] = _digest(handoff["visits"])
    return handoff


def build_study_handoff(project_root: Path) -> dict[str, Any]:
    """Read the roster and its reproducible fingerprint without exporting a file."""
    return _annotate_roster(
        _build_study_evidence(project_root), read_visit_version_decisions(project_root),
    )


def _check_export_collection(db: sqlite3.Connection, study_id: str) -> None:
    if db.execute(
        "SELECT 1 FROM study WHERE collection_complete=1 AND study_id=?", (study_id,),
    ).fetchone() is None:
        raise ValueError(
            "Collection reopened or the study changed during export. Review the updated study."
        )


def _handoff_chunks(handoff: dict[str, Any]) -> Iterator[str]:
    """Batch JSON tokens so neither a full token list nor a second roster is needed."""
    tokens = json.JSONEncoder(ensure_ascii=False, indent=2, allow_nan=False).iterencode(handoff)
    while chunk := "".join(islice(tokens, 8192)):
        yield chunk


def export_study_handoff(project_root: Path, destination: Path) -> Path:
    """Write an atomic, portable cohort document when the operator requests it."""
    destination = Path(destination)
    if destination.suffix.lower() != ".fpvsconfig":
        raise ValueError("Choose a .fpvsconfig file for the completed study.")
    # Serialize the evidence read with sequence reservation and publication.
    with project_reporting_lock(project_root):
        handoff = _build_study_evidence(project_root, reporting_lock_held=True)
        if not handoff["collection_complete"]:
            raise ValueError("Mark collection complete before exporting the whole study.")
        if not handoff["visits"]:
            raise ValueError("There are no retained research visits to export.")

        with study_transaction(project_root) as db:
            _check_export_collection(db, handoff["study_id"])
            _annotate_roster(handoff, latest_visit_version_decisions(db))
            db.execute(
                "CREATE TABLE IF NOT EXISTS roster_exports("
                "sequence INTEGER PRIMARY KEY, revision TEXT NOT NULL)"
            )
            previous = db.execute(
                "SELECT sequence, revision FROM roster_exports ORDER BY sequence DESC LIMIT 1"
            ).fetchone()
            if previous and previous["revision"] == handoff["roster_revision"]:
                handoff["roster_sequence"] = previous["sequence"]
            else:
                handoff["roster_sequence"] = db.execute(
                    "INSERT INTO roster_exports(revision) VALUES(?)",
                    (handoff["roster_revision"],),
                ).lastrowid

        # Commit the reservation before any destination can expose the sequence.
        # A retry of the same evidence can reuse it after an interrupted write.
        with staged_text_write(destination, _handoff_chunks(handoff)) as paths:
            with study_transaction(project_root) as db:
                _check_export_collection(db, handoff["study_id"])
                replace_file_atomically(*paths)
    return destination
