"""Project-local interruption checkpoints and read-only, occurrence-specific recovery."""

from __future__ import annotations

import errno
import hashlib
import logging
import os
import re
import stat
import sys
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from threading import Event
from typing import BinaryIO, Literal, TypeVar
from uuid import UUID, uuid4, uuid5

from pydantic import BaseModel, ConfigDict, Field, model_validator

from fpvs_studio.core.execution import AcquisitionEvidence
from fpvs_studio.core.paths import (
    filesystem_path,
    resolve_project_relative_path,
    to_project_relative_posix,
)
from fpvs_studio.core.serialization import (
    atomic_text_write,
    model_to_json,
    read_file_prefix,
    write_json_file,
)
from fpvs_studio.core.session_plan import SessionBlock, SessionEntry, SessionPlan, VisitContinuation
from fpvs_studio.core.study_lifecycle import read_study
from fpvs_studio.core.study_versions import _asset_stamp, current_version

RecoveryStage = Literal[
    "setup",
    "pre_condition",
    "armed",
    "transition",
    "playback",
    "post_condition",
    "feedback",
    "between_conditions",
    "finalizing",
    "completion_unknown",
]
_DIRECTORY = "logs/.condition-recovery"
_CONTENTION = {errno.EACCES, errno.EAGAIN, errno.EDEADLK}
_Model = TypeVar("_Model", bound=BaseModel)
_LOGGER = logging.getLogger(__name__)
_MAX_LEGACY_PLAN_SIGNATURES = 256
_MAX_LEGACY_SIGNATURE_TEXT = 16384
_PlanSignature = tuple[str, str | None, tuple[tuple[str, str, str], ...]]
_LegacyPlanInventory = dict[Path, tuple[str, _PlanSignature | None, tuple[int, ...]]]


@dataclass(frozen=True)
class InterruptedCondition:
    execution_id: str
    participant_number: str
    participant_session_number: int | None
    session_id: str | None
    run_id: str
    run_ordinal: int
    total_runs: int
    condition_id: str
    condition_name: str
    completed_run_ids: tuple[str, ...]
    not_started_run_ids: tuple[str, ...]
    completed_run_labels: tuple[str, ...]
    not_started_run_labels: tuple[str, ...]
    stage: RecoveryStage
    playback_completed: bool
    status: Literal["interrupted", "unverified"]
    can_rerun: bool
    evidence_path: str
    updated_at: datetime
    acknowledged_at: datetime | None = None
    protocol_version_id: str | None = None
    stopped: bool = False
    continuation: VisitContinuation | None = None
    resume_index: int | None = None
    successor: str | None = None
    plan_sha256: str | None = None
    accessible_colors: bool = False
    gamepad_indices: tuple[int, ...] = ()

    def needs_gamepad(self, *, resume: bool) -> bool:
        if resume:
            start = self.resume_index
            return start is not None and any(i >= start for i in self.gamepad_indices)
        return self.run_ordinal - 1 in self.gamepad_indices

    @property
    def can_continue(self) -> bool:
        return bool(
            self.can_rerun and self.protocol_version_id and self.resume_index is not None
            and self.successor is None and self.status == "interrupted"
        )


@dataclass(frozen=True)
class ConditionRecoveryReport:
    records: tuple[InterruptedCondition, ...] = ()
    warnings: tuple[str, ...] = ()


class _StudyRunIdentity(BaseModel):
    format_version: Literal[1]
    study_id: UUID | None
    project_id: str
    execution_id: str
    participant_number: str
    participant_session_number: int | None
    session_id: str | None
    protocol_version_id: UUID | None


class _Acknowledgement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["1"] = "1"
    project_id: str
    execution_id: str
    run_id: str
    session_id: str | None = None
    participant_number: str
    participant_session_number: int | None = None
    condition_id: str
    evidence_path: str
    evidence_updated_at: datetime
    acknowledged_at: datetime


class _Run(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_id: str = Field(min_length=1)
    condition_id: str = Field(min_length=1)
    condition_name: str = Field(min_length=1)


class _Checkpoint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["1"] = "1"
    execution_id: str
    project_id: str
    participant_number: str
    participant_session_number: int | None = None
    session_id: str
    state: Literal["running", "completed", "cancelled", "interrupted", "stopped"] = "running"
    plan_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    continuation: VisitContinuation | None = None
    accessible_colors: bool = False
    stage: RecoveryStage = "setup"
    current_run_id: str | None = None
    completed_run_ids: list[str] = Field(default_factory=list)
    started_run_ids: list[str] = Field(default_factory=list)
    runs: list[_Run]
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @model_validator(mode="after")
    def validate_progress(self) -> _Checkpoint:
        run_ids = [run.run_id for run in self.runs]
        planned = set(run_ids)
        started = set(self.started_run_ids)
        completed = set(self.completed_run_ids)
        if len(planned) != len(run_ids):
            raise ValueError("Recovery run identifiers must be unique.")
        if len(started) != len(self.started_run_ids) or len(completed) != len(
            self.completed_run_ids
        ):
            raise ValueError("Recovery progress identifiers must be unique.")
        if not completed <= started <= planned:
            raise ValueError("Recovery progress must refer to started, planned runs.")
        if self.current_run_id is not None and self.current_run_id not in started:
            raise ValueError("The current recovery run must be a started, planned run.")
        if self.current_run_id is None and started:
            raise ValueError("Started recovery progress requires a current run.")
        return self


def _lock(stream: BinaryIO) -> None:
    if sys.platform == "win32":
        import msvcrt

        stream.seek(0)
        msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock(stream: BinaryIO) -> None:
    if sys.platform == "win32":
        import msvcrt

        stream.seek(0)
        msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def _child_id(parent: str) -> str:
    # The exclusive lifetime lock doubles as a permanent, single-successor claim.
    return uuid5(UUID(parent), "fpvs-studio-continuation-v1").hex


def _resume_index(checkpoint: _Checkpoint) -> int | None:
    """Require a contiguous finished prefix. Playback alone does not finish post-tasks."""
    ids = [run.run_id for run in checkpoint.runs]
    started = checkpoint.started_run_ids
    done = checkpoint.completed_run_ids
    if (not checkpoint.plan_sha256 or not checkpoint.participant_session_number
            or checkpoint.stage == "finalizing" or not ids
            or started != ids[:len(started)] or done != ids[:len(done)]
            or checkpoint.current_run_id != (started[-1] if started else None)):
        return None
    if checkpoint.stage == "setup":
        return 0 if not started else None
    if not started:
        return None
    if checkpoint.stage in ("feedback", "between_conditions"):
        return len(done) if done == started and len(done) < len(ids) else None
    if checkpoint.stage in ("armed", "transition", "playback", "pre_condition", "post_condition"):
        if done == started[:-1] or checkpoint.stage == "post_condition" and done == started:
            return len(started) - 1
    return None


class ConditionRecoveryRecorder:
    """Persist recording recovery at safe boundaries under an OS lifetime lock.

    Disabled Test/Pilot executions keep only in-memory progress and export identity.
    """

    def __init__(
        self,
        project_root: Path,
        plan: SessionPlan,
        *,
        participant_number: str,
        participant_session_number: int | None,
        enabled: bool = True,
        accessible_colors: bool = False,
    ) -> None:
        link = plan.continuation
        self.execution_id = _child_id(link.parent_execution_id) if link else uuid4().hex
        self._path: Path | None = None
        self._stream: BinaryIO | None = None
        self._locked = False
        self.checkpoint = _Checkpoint(
            execution_id=self.execution_id,
            project_id=plan.project_id,
            participant_number=participant_number,
            participant_session_number=participant_session_number,
            session_id=plan.session_id,
            continuation=link,
            accessible_colors=accessible_colors,
            runs=[
                _Run(
                    run_id=entry.run_id,
                    condition_id=entry.condition_id,
                    condition_name=entry.condition_name,
                )
                for entry in plan.ordered_entries()
            ],
        )
        if not enabled:
            return
        self._path = resolve_project_relative_path(
            project_root,
            f"{_DIRECTORY}/{self.execution_id}.json",
        )
        self._path.parent.mkdir(parents=True, exist_ok=True)
        if self._path.exists():
            raise ValueError("This session already has a continuation.")
        self._stream = self._path.with_suffix(".lock").open("x+b")
        try:
            self._stream.write(b"0")
            self._stream.flush()
            _lock(self._stream)
            self._locked = True
            snapshot = self._path.with_suffix(".plan.json")
            # Match write_json_file's native newlines. Hash the exact intended bytes
            # before publishing, without reopening an externally replaceable file.
            payload = model_to_json(plan).replace("\n", os.linesep)
            self.checkpoint.plan_sha256 = hashlib.sha256(payload.encode("utf-8")).hexdigest()
            atomic_text_write(snapshot, payload, newline="")
            self._write()
        except BaseException:
            self.close()
            raise

    def _write(self) -> None:
        self.checkpoint.updated_at = datetime.now(timezone.utc)
        if self._path is not None:
            write_json_file(self._path, self.checkpoint)

    def start_run(
        self, run_id: str, *, playback_armed: bool = False, has_pre_tasks: bool = True,
    ) -> None:
        self.checkpoint.current_run_id = run_id
        if run_id not in self.checkpoint.started_run_ids:
            self.checkpoint.started_run_ids.append(run_id)
        if playback_armed:
            self.stage("armed")
        else:
            self.stage("pre_condition" if has_pre_tasks else "transition")

    def stage(self, stage: RecoveryStage) -> None:
        self.checkpoint.stage = stage
        self._write()

    def playback_finished(self, run_id: str, *, aborted: bool) -> None:
        if not aborted and run_id not in self.checkpoint.completed_run_ids:
            self.checkpoint.completed_run_ids.append(run_id)
        self.stage("playback" if aborted else "post_condition")

    def finish(self, state: Literal["completed", "cancelled", "interrupted", "stopped"]) -> None:
        self.checkpoint.state = state
        self._write()
        if self._path is not None and state in {"completed", "cancelled"}:
            # Keep the small terminal marker to suppress historical acquisition fallback;
            # only interrupted launches need a duplicate, potentially large compiled plan.
            try:
                self._path.with_suffix(".plan.json").unlink(missing_ok=True)
            except OSError:
                _LOGGER.warning("Could not retire a completed condition recovery plan.")

    def close(self) -> None:
        if self._stream is not None and not self._stream.closed:
            if self._locked:
                _unlock(self._stream)
                self._locked = False
            self._stream.close()


def _inactive(project_root: Path, path: Path) -> bool:
    """Missing or unreadable lifetime evidence is not proof that an owner exited."""
    lock_path = resolve_project_relative_path(
        project_root,
        to_project_relative_posix(project_root, path.with_suffix(".lock")),
    )
    with lock_path.open("rb") as stream:
        try:
            _lock(stream)
        except OSError as error:
            if error.errno in _CONTENTION:
                return False
            raise
        _unlock(stream)
        return True


def _bounded_read(
    path: Path,
    model: type[_Model],
    *,
    limit: int = 32 * 1024 * 1024,
    expected_sha256: str | None = None,
) -> _Model:
    payload = read_file_prefix(path, limit + 1)
    if len(payload) > limit:
        raise ValueError("Recovery record exceeds its size limit.")
    if expected_sha256 and hashlib.sha256(payload).hexdigest() != expected_sha256:
        raise ValueError("Saved schedule differs from the original recording.")
    return model.model_validate_json(payload)


@dataclass(frozen=True)
class StudyRunProgress:
    continuation: VisitContinuation | None
    started_run_ids: frozenset[str]
    completed_run_ids: frozenset[str]
    ended: bool
    restart_offset: int | None


def study_run_progress(root: Path, evidence: AcquisitionEvidence) -> StudyRunProgress | None:
    """Read corroborating occurrence progress without altering execution evidence."""
    execution_id = evidence.execution_id
    if not re.fullmatch(r"[0-9a-f]{32}", execution_id):
        return None
    try:
        path = resolve_project_relative_path(root, f"{_DIRECTORY}/{execution_id}.json")
        checkpoint = _bounded_read(path, _Checkpoint, limit=1024 * 1024)
    except (OSError, ValueError):
        return None
    if (
        checkpoint.execution_id != execution_id
        or checkpoint.project_id != evidence.project_id
        or checkpoint.participant_number != evidence.participant_number
        or checkpoint.participant_session_number != evidence.participant_session_number
        or checkpoint.session_id != evidence.session_id
        or [(run.run_id, run.condition_id, run.condition_name) for run in checkpoint.runs]
        != [(run.run_id, run.condition_id, run.condition_name) for run in evidence.runs]
    ):
        return None

    link = checkpoint.continuation
    if link and (
        execution_id != _child_id(link.parent_execution_id)
        or not re.fullmatch(
            f"continuation-{link.parent_execution_id}-[0-9a-f]{{32}}", checkpoint.session_id,
        )
    ):
        return None
    started = frozenset(checkpoint.started_run_ids)
    if any(run.state != "not_started" and run.run_id not in started for run in evidence.runs):
        return None

    ended = checkpoint.state != "running" or evidence.state in {
        "completed", "aborted", "interrupted",
    }
    if not ended:
        try:
            ended = _inactive(root, path)
        except (OSError, ValueError):
            pass  # Missing lifetime evidence cannot establish that an active attempt ended.
    completed = set(checkpoint.completed_run_ids)
    if checkpoint.stage == "post_condition" and checkpoint.current_run_id is not None:
        completed.discard(checkpoint.current_run_id)
    resumable = (
        ended and checkpoint.state in {"running", "stopped", "interrupted"}
        and evidence.state != "completed"
    )
    return StudyRunProgress(
        link, started, frozenset(completed), ended,
        _resume_index(checkpoint) if resumable else None,
    )


def _labels(runs: list[_Run], ids: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(
        f"Run {index}: {run.condition_name} ({run.run_id})"
        for index, run in enumerate(runs, 1)
        if run.run_id in ids
    )


def _original_plan_candidates(
    project_root: Path, source: _Checkpoint | AcquisitionEvidence
) -> Iterator[tuple[Path, _PlanSignature, bool]]:
    path = resolve_project_relative_path(
        project_root, f"{_DIRECTORY}/{source.execution_id}.plan.json"
    )
    dedicated = path.exists()
    if not dedicated and isinstance(source, _Checkpoint) and source.plan_sha256:
        return
    candidates = [path] if dedicated else []
    runs = resolve_project_relative_path(project_root, "runs")
    if not candidates and runs.exists():
        candidates.extend(runs.glob("*/session_plan.json"))
    expected_runs = tuple((run.run_id, run.condition_id, run.condition_name) for run in source.runs)
    if len({run[0] for run in expected_runs}) != len(expected_runs):
        raise ValueError("Recovery run identifiers must be unique.")
    expected = (source.project_id, source.session_id, expected_runs)
    for candidate in candidates:
        relative = to_project_relative_posix(project_root, candidate)
        checked = resolve_project_relative_path(project_root, relative)
        yield checked, expected, not dedicated


def _read_original_plan(
    path: Path, source: _Checkpoint | AcquisitionEvidence,
) -> SessionPlan | None:
    try:
        return _bounded_read(
            path, SessionPlan, limit=128 * 1024 * 1024,
            expected_sha256=source.plan_sha256 if isinstance(source, _Checkpoint) else None,
        )
    except (OSError, ValueError):
        return None


def _original_plan_signature(plan: SessionPlan) -> _PlanSignature | None:
    entries = plan.ordered_entries()
    if any(entry.run_spec.project_id != plan.project_id for entry in entries):
        return None
    return (
        plan.project_id,
        plan.session_id,
        tuple((entry.run_id, entry.condition_id, entry.condition_name) for entry in entries),
    )


def _original_plan(
    project_root: Path, source: _Checkpoint | AcquisitionEvidence,
) -> SessionPlan | None:
    for path, expected, _legacy in _original_plan_candidates(project_root, source):
        plan = _read_original_plan(path, source)
        if plan is not None and _original_plan_signature(plan) == expected:
            return plan
    return None


def _legacy_plan_stamp(path: Path) -> str | None:
    try:
        info = path.stat()
        if stat.S_ISREG(info.st_mode) and info.st_ino:
            return _asset_stamp(path, info)
    except OSError:
        pass
    return None


def _legacy_signature_fits(signature: _PlanSignature | None) -> bool:
    if signature is None:
        return True
    project, session, runs = signature
    characters = len(project) + len(session or "") + sum(
        len(run_id) + len(condition_id) + len(name) for run_id, condition_id, name in runs
    )
    return characters <= _MAX_LEGACY_SIGNATURE_TEXT


def gamepad_run_indices(plan: SessionPlan) -> tuple[int, ...]:
    return tuple(
        index for index, entry in enumerate(plan.ordered_entries())
        if entry.run_spec.detection and entry.run_spec.detection.gamepad
    )


def _original_plan_available(
    project_root: Path, source: _Checkpoint | AcquisitionEvidence, inventory: _LegacyPlanInventory,
) -> tuple[int, ...] | None:
    """None means unavailable. Reuse this read to identify required response checks."""
    for path, expected, legacy in _original_plan_candidates(project_root, source):
        stamp = _legacy_plan_stamp(path) if legacy else None
        cached = inventory.get(path) if stamp is not None else None
        if cached is not None and cached[0] == stamp:
            if cached[1] == expected:
                return cached[2]
            continue
        plan = _read_original_plan(path, source)
        if plan is None:
            continue
        signature = _original_plan_signature(plan)
        indices = gamepad_run_indices(plan)
        if (
            stamp is not None
            and len(inventory) < _MAX_LEGACY_PLAN_SIGNATURES
            and _legacy_signature_fits(signature)
            and stamp == _legacy_plan_stamp(path)
        ):
            inventory[path] = (stamp, signature, indices)
        if signature == expected:
            return indices
    return None


def _acknowledgement_path(project_root: Path, record: InterruptedCondition) -> Path:
    identity = hashlib.sha256(f"{record.execution_id}\0{record.run_id}".encode()).hexdigest()
    relative = f"{_DIRECTORY}/acknowledgements/{identity}.json"
    # Check the lexical path before the shared resolver follows existing links.
    path = filesystem_path(project_root).resolve()
    for component in relative.split("/"):
        path /= component
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        reparse = getattr(info, "st_file_attributes", 0) & 0x400
        tag = getattr(info, "st_reparse_tag", 0)
        # Cloud placeholders may live in projects; name-surrogate tags redirect paths.
        if stat.S_ISLNK(info.st_mode) or tag & 0x20000000 or (reparse and not tag):
            raise ValueError(
                "Interruption acknowledgements cannot use links or directory redirects."
            )
        if component == f"{identity}.json" and (
            not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
        ):
            raise ValueError("The interruption acknowledgement is not a private regular file.")
    return resolve_project_relative_path(project_root, relative)


def _acknowledgement(
    record: InterruptedCondition, project_id: str, acknowledged_at: datetime,
) -> _Acknowledgement:
    return _Acknowledgement(
        project_id=project_id,
        execution_id=record.execution_id,
        run_id=record.run_id,
        session_id=record.session_id,
        participant_number=record.participant_number,
        participant_session_number=record.participant_session_number,
        condition_id=record.condition_id,
        evidence_path=record.evidence_path,
        evidence_updated_at=record.updated_at,
        acknowledged_at=acknowledged_at,
    )


def _acknowledged_at(
    project_root: Path, record: InterruptedCondition, project_id: str,
) -> datetime | None:
    path = _acknowledgement_path(project_root, record)
    if not path.exists():
        return None
    saved = _bounded_read(path, _Acknowledgement, limit=64 * 1024)
    expected = _acknowledgement(record, project_id, saved.acknowledged_at)
    identity_fields = {"acknowledged_at", "evidence_updated_at"}
    if saved.model_dump(exclude=identity_fields) != expected.model_dump(exclude=identity_fields):
        raise ValueError("The interruption acknowledgement does not match its evidence.")
    return saved.acknowledged_at if saved.evidence_updated_at == record.updated_at else None


def _is_test_checkpoint(project_root: Path, checkpoint: _Checkpoint) -> bool:
    """Recognize old Test/Pilot runs only through matching recording evidence."""
    try:
        path = resolve_project_relative_path(
            project_root, f"logs/acquisition/{checkpoint.execution_id}.acquisition-v1.json",
        )
        evidence = _bounded_read(path, AcquisitionEvidence)
    except (OSError, ValueError):
        # Unknown provenance remains recoverable. The ordinary acquisition scan
        # still reports malformed evidence instead of hiding its warning.
        return False
    return (
        evidence.recording.effective_backend == "null"
        and evidence.execution_id == checkpoint.execution_id
        and evidence.project_id == checkpoint.project_id
        and evidence.participant_number == checkpoint.participant_number
        and evidence.participant_session_number == checkpoint.participant_session_number
        and evidence.session_id == checkpoint.session_id
        and [(run.run_id, run.condition_id, run.condition_name) for run in evidence.runs]
        == [(run.run_id, run.condition_id, run.condition_name) for run in checkpoint.runs]
    )


def _frozen_protocol_version(
    project_root: Path, source: _Checkpoint | AcquisitionEvidence
) -> str | None:
    path = resolve_project_relative_path(
        project_root, f"logs/acquisition/{source.execution_id}.study-run-v1.json"
    )
    if not path.exists():
        return None
    identity = _bounded_read(path, _StudyRunIdentity)
    if (
        identity.project_id != source.project_id
        or identity.execution_id != source.execution_id
        or identity.participant_number != source.participant_number
        or identity.participant_session_number != source.participant_session_number
        or identity.session_id != source.session_id
    ):
        raise ValueError("The retained study record belongs to another visit.")
    if identity.protocol_version_id is None:
        return None
    state = read_study(project_root)
    if state is None or str(identity.study_id) != state.study_id:
        raise ValueError("The original study identity cannot be verified.")
    return str(identity.protocol_version_id)


def query_condition_recovery(
    project_root: Path, *, include_acknowledged: bool = True,
) -> ConditionRecoveryReport:
    """Inspect known project records without creating, rewriting or deleting any file."""
    records: list[InterruptedCondition] = []
    warnings: list[str] = []
    legacy_plans: _LegacyPlanInventory = {}

    def add_record(record: InterruptedCondition, source: _Checkpoint | AcquisitionEvidence) -> None:
        try:
            record = replace(
                record, acknowledged_at=_acknowledged_at(project_root, record, source.project_id),
            )
        except (OSError, ValueError):
            warnings.append(
                "Could not inspect interruption acknowledgement for execution "
                f"{record.execution_id}."
            )
        if include_acknowledged or record.acknowledged_at is None:
            indices = _original_plan_available(project_root, source, legacy_plans)
            frozen_available = indices is not None
            version_id = None
            try:
                version_id = _frozen_protocol_version(project_root, source)
                if version_id and frozen_available:
                    active = current_version(project_root)
                    frozen_available = active is not None and active.version_id == version_id
            except (OSError, ValueError) as exc:
                warnings.append(f"Cannot verify the protocol for {source.execution_id}: {exc}")
                frozen_available = False
            record = replace(
                record, can_rerun=frozen_available, protocol_version_id=version_id,
                gamepad_indices=indices or (),
            )
            records.append(record)
            if not record.can_rerun:
                warnings.append(
                    f"Original schedule or protocol unavailable for {record.execution_id}."
                )

    known: set[str] = set()
    directory = resolve_project_relative_path(project_root, _DIRECTORY)
    candidates = sorted(directory.glob("*.json")) if directory.exists() else []
    for candidate in candidates:
        if candidate.name.endswith(".plan.json"):
            continue
        try:
            path = resolve_project_relative_path(project_root, f"{_DIRECTORY}/{candidate.name}")
            checkpoint = _bounded_read(path, _Checkpoint, limit=1024 * 1024)
            if checkpoint.execution_id != candidate.stem:
                raise ValueError("Recovery execution identifier does not match its filename.")
            known.add(checkpoint.execution_id)
            # Terminal checkpoints already suppress legacy fallback. The separate
            # acquisition scan still validates their receipts.
            if checkpoint.state in {"completed", "cancelled"}:
                continue
            if _is_test_checkpoint(project_root, checkpoint) or not _inactive(project_root, path):
                continue
            runs = checkpoint.runs
            if not runs:
                continue
            run = (
                runs[0]
                if checkpoint.current_run_id is None
                else next(run for run in runs if run.run_id == checkpoint.current_run_id)
            )
            resume_index = _resume_index(checkpoint)
            successor = None
            if resume_index is not None:
                child = _child_id(checkpoint.execution_id)
                child_path = resolve_project_relative_path(
                    project_root, f"{_DIRECTORY}/{child}.json",
                )
                if child_path.exists() or child_path.with_suffix(".lock").exists():
                    successor = "Continuation claim present. Review the linked session."
                    try:
                        linked = _bounded_read(child_path, _Checkpoint, limit=1024 * 1024)
                        if (linked.execution_id != child or not linked.continuation
                                or linked.continuation.parent_execution_id
                                != checkpoint.execution_id
                                or linked.participant_number != checkpoint.participant_number
                                or linked.project_id != checkpoint.project_id):
                            raise ValueError("Invalid continuation identity.")
                        state = linked.state
                        if state == "running" and _inactive(project_root, child_path):
                            state = "interrupted"
                        visit = linked.participant_session_number
                        successor = f"Continued in session {visit} ({state})."
                        if not include_acknowledged:
                            continue
                    except (OSError, ValueError):
                        warnings.append(f"Could not verify continuation {child}.")
            completed = tuple(checkpoint.completed_run_ids)
            not_started = tuple(
                item.run_id for item in runs if item.run_id not in checkpoint.started_run_ids
            )
            add_record(
                InterruptedCondition(
                    execution_id=checkpoint.execution_id,
                    participant_number=checkpoint.participant_number,
                    participant_session_number=checkpoint.participant_session_number,
                    session_id=checkpoint.session_id,
                    run_id=run.run_id,
                    run_ordinal=runs.index(run) + 1,
                    total_runs=len(runs),
                    condition_id=run.condition_id,
                    condition_name=run.condition_name,
                    completed_run_ids=completed,
                    not_started_run_ids=not_started,
                    completed_run_labels=_labels(runs, completed),
                    not_started_run_labels=_labels(runs, not_started),
                    stage=checkpoint.stage,
                    playback_completed=run.run_id in completed,
                    status="interrupted",
                    can_rerun=False,
                    evidence_path=to_project_relative_posix(project_root, path),
                    updated_at=checkpoint.updated_at,
                    stopped=checkpoint.state == "stopped",
                    resume_index=resume_index,
                    successor=successor,
                    plan_sha256=checkpoint.plan_sha256,
                    accessible_colors=checkpoint.accessible_colors,
                    continuation=checkpoint.continuation,
                ), checkpoint,
            )
        except (OSError, ValueError):
            warnings.append(f"Could not inspect recovery record {candidate.name}.")
            known.add(candidate.stem)

    acquisition = resolve_project_relative_path(project_root, "logs/acquisition")
    for candidate in (
        sorted(acquisition.glob("*.acquisition-v1.json")) if acquisition.exists() else []
    ):
        try:
            path = resolve_project_relative_path(project_root, f"logs/acquisition/{candidate.name}")
            evidence = _bounded_read(path, AcquisitionEvidence)
            if candidate.name != f"{evidence.execution_id}.acquisition-v1.json":
                raise ValueError("Acquisition execution identifier does not match its filename.")
            if evidence.recording.effective_backend == "null":
                continue
            if evidence.execution_id in known or evidence.state not in {"running", "interrupted"}:
                continue
            if not evidence.runs:
                continue
            active = next(
                (run for run in evidence.runs if run.state in {"started", "interrupted"}), None
            )
            if active is None:
                active = next(
                    (run for run in reversed(evidence.runs) if run.state == "completed"), None
                )
            if active is None:
                continue
            runs = [
                _Run(
                    run_id=run.run_id,
                    condition_id=run.condition_id,
                    condition_name=run.condition_name,
                )
                for run in evidence.runs
            ]
            completed = tuple(run.run_id for run in evidence.runs if run.state == "completed")
            not_started = tuple(run.run_id for run in evidence.runs if run.state == "not_started")
            add_record(
                InterruptedCondition(
                    execution_id=evidence.execution_id,
                    participant_number=evidence.participant_number,
                    participant_session_number=evidence.participant_session_number,
                    session_id=evidence.session_id,
                    run_id=active.run_id,
                    run_ordinal=evidence.runs.index(active) + 1,
                    total_runs=len(runs),
                    condition_id=active.condition_id,
                    condition_name=active.condition_name,
                    completed_run_ids=completed,
                    not_started_run_ids=not_started,
                    completed_run_labels=_labels(runs, completed),
                    not_started_run_labels=_labels(runs, not_started),
                    stage="completion_unknown",
                    playback_completed=active.state == "completed",
                    status="unverified",
                    can_rerun=False,
                    evidence_path=to_project_relative_posix(project_root, path),
                    updated_at=evidence.updated_at_utc,
                ), evidence,
            )
        except (OSError, ValueError):
            warnings.append(f"Could not inspect acquisition record {candidate.name}.")
    records.sort(key=lambda record: record.updated_at.timestamp(), reverse=True)
    return ConditionRecoveryReport(tuple(records), tuple(warnings))


def ensure_project_update_recovery_ready(
    project_root: Path,
    *,
    cancel_event: Event | None = None,
) -> None:
    """Read readiness before replacing authored assets; never resolve evidence implicitly.

    This probes existing execution lifetime locks, not a project-wide launch lock.
    Other Studio instances must remain closed through the update. Reviewed history
    stays intact; an original historical rerun after updating requires restoring the
    corresponding authored backup first.
    """
    busy = (
        "Close other Studio instances and resolve interrupted runs before updating "
        "this project, or download separately to retain the current setup."
    )
    unreadable = (
        "Interruption evidence needs review before updating this project. Close other "
        "Studio instances and resolve interrupted runs, or download separately."
    )

    def check_cancel() -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError("Project update canceled.")

    check_cancel()
    try:
        known: set[str] = set()
        directory = resolve_project_relative_path(project_root, _DIRECTORY)
        locks = list(directory.glob("*.lock")) if directory.exists() else []
        for lock in locks:
            check_cancel()
            if not _inactive(project_root, lock.with_suffix(".json")):
                raise ValueError(busy)
        candidates = list(directory.glob("*.json")) if directory.exists() else []
        for candidate in candidates:
            check_cancel()
            if candidate.name.endswith(".plan.json"):
                continue
            path = resolve_project_relative_path(project_root, f"{_DIRECTORY}/{candidate.name}")
            checkpoint = _bounded_read(path, _Checkpoint, limit=1024 * 1024)
            if checkpoint.execution_id != candidate.stem:
                raise ValueError(unreadable)
            known.add(checkpoint.execution_id)
            if checkpoint.state in {"completed", "cancelled"}:
                continue
            if _is_test_checkpoint(project_root, checkpoint):
                continue
            if not _inactive(project_root, path):
                raise ValueError(busy)
        report = query_condition_recovery(project_root, include_acknowledged=True)
        check_cancel()
        if any(record.can_rerun and record.acknowledged_at is None
               and not record.successor for record in report.records):
            raise ValueError(busy)
        reviewed = {
            record.execution_id for record in report.records if record.acknowledged_at is not None
        }
        acquisition = resolve_project_relative_path(project_root, "logs/acquisition")
        candidates = list(acquisition.glob("*.acquisition-v1.json")) if acquisition.exists() else []
        for candidate in candidates:
            check_cancel()
            path = resolve_project_relative_path(
                project_root,
                f"logs/acquisition/{candidate.name}",
            )
            evidence = _bounded_read(path, AcquisitionEvidence)
            if candidate.name != f"{evidence.execution_id}.acquisition-v1.json":
                raise ValueError(unreadable)
            if evidence.recording.effective_backend == "null":
                continue
            if (
                evidence.execution_id not in known
                and evidence.state in {"running", "interrupted"}
                and evidence.execution_id not in reviewed
            ):
                raise ValueError(busy)
        check_cancel()
    except InterruptedError:
        raise
    except (OSError, ValueError) as error:
        if isinstance(error, ValueError) and str(error) in {busy, unreadable}:
            raise
        raise ValueError(unreadable) from error


def acknowledge_condition_recovery(
    project_root: Path, records: tuple[InterruptedCondition, ...],
) -> None:
    """Persist explicit acknowledgement without changing incomplete research evidence."""
    if not records:
        return
    current = {
        (record.execution_id, record.run_id): record
        for record in query_condition_recovery(project_root).records
    }
    pending: dict[Path, _Acknowledgement] = {}
    acknowledged_at = datetime.now(timezone.utc)
    for record in records:
        refreshed = current.get((record.execution_id, record.run_id))
        if refreshed is None or replace(
            refreshed, acknowledged_at=None, can_rerun=False,
        ) != replace(
            record, acknowledged_at=None, can_rerun=False,
        ):
            raise ValueError("The interruption evidence changed; refresh it before acknowledging.")
        path = resolve_project_relative_path(project_root, refreshed.evidence_path)
        source: _Checkpoint | AcquisitionEvidence
        if refreshed.status == "interrupted":
            source = _bounded_read(path, _Checkpoint, limit=1024 * 1024)
            updated_at = source.updated_at
        else:
            source = _bounded_read(path, AcquisitionEvidence)
            updated_at = source.updated_at_utc
        if source.execution_id != refreshed.execution_id or updated_at != refreshed.updated_at:
            raise ValueError("The interruption evidence changed; refresh it before acknowledging.")
        if _acknowledged_at(project_root, refreshed, source.project_id) is None:
            pending[_acknowledgement_path(project_root, refreshed)] = _acknowledgement(
                refreshed, source.project_id, acknowledged_at,
            )
    # Validate the entire requested batch first. Atomic per-record writes are
    # idempotent, so a surfaced I/O failure can be retried without losing history.
    for path, acknowledgement in pending.items():
        write_json_file(path, acknowledgement)


def _reviewed_plan(
    project_root: Path,
    record: InterruptedCondition,
    *,
    allow_unverified: bool = False,
) -> SessionPlan:
    """Recheck identity, lifetime and frozen snapshot before either recovery action."""
    current = next(
        (
            item
            for item in query_condition_recovery(project_root).records
            if item.execution_id == record.execution_id and item.run_id == record.run_id
        ),
        None,
    )
    if current is None or not current.can_rerun:
        raise ValueError(
            "The original condition is unavailable or this execution is still running."
        )
    if replace(current, acknowledged_at=None) != replace(record, acknowledged_at=None):
        raise ValueError("The recovery evidence changed; refresh it before rerunning.")
    if current.status == "unverified" and not allow_unverified:
        raise ValueError(
            "Confirm that the original session is no longer running before rerunning it."
        )
    path = resolve_project_relative_path(project_root, current.evidence_path)
    source: _Checkpoint | AcquisitionEvidence
    if current.status == "unverified":
        source = _bounded_read(path, AcquisitionEvidence)
    else:
        source = _bounded_read(path, _Checkpoint, limit=1024 * 1024)
    if (
        source.execution_id != current.execution_id
        or source.session_id != current.session_id
        or source.participant_number != current.participant_number
        or source.participant_session_number != current.participant_session_number
        or len(source.runs) != current.total_runs
        or (
            source.runs[current.run_ordinal - 1].run_id,
            source.runs[current.run_ordinal - 1].condition_id,
            source.runs[current.run_ordinal - 1].condition_name,
        )
        != (current.run_id, current.condition_id, current.condition_name)
    ):
        raise ValueError("The recovery evidence changed; refresh it before rerunning.")
    plan = _original_plan(project_root, source)
    if plan is None:
        raise ValueError("The original compiled session plan is unavailable.")
    return plan


def build_recovery_session_plan(
    project_root: Path, record: InterruptedCondition, *, allow_unverified: bool = False,
) -> SessionPlan:
    plan = _reviewed_plan(project_root, record, allow_unverified=allow_unverified)
    selected = next(entry for entry in plan.ordered_entries() if entry.run_id == record.run_id)
    return _single_occurrence_plan(plan, selected)


def build_replacement_session_plan(plan: SessionPlan, condition_id: str) -> SessionPlan:
    """Explicit current-setup replacement; callers must disclose its new schedule/seed."""
    selected = next(
        (entry for entry in plan.ordered_entries() if entry.condition_id == condition_id),
        None,
    )
    if selected is None:
        raise ValueError("The condition is no longer present in the newly compiled project.")
    return _single_occurrence_plan(plan, selected)


def _single_occurrence_plan(plan: SessionPlan, selected: SessionEntry) -> SessionPlan:
    entry = selected.model_copy(
        deep=True,
        update={
            "global_order_index": 0,
            "block_index": 0,
            "index_within_block": 0,
        },
    )
    authored_flow = plan.authored_task_flow
    schema = _suffix_schema(plan, [entry])
    if authored_flow and {
        item.run_spec.scene_stream is not None for block in plan.blocks for item in block.entries
    } == {True, False}:
        # A standalone ordinary rerun lacks the masking group's closing page.
        if entry.run_spec.scene_stream is None:
            authored_flow = None
    recovered = plan.model_copy(
        deep=True,
        update={
            "schema_version": schema,
            "authored_task_flow": authored_flow,
            "session_id": f"recovery-{uuid4().hex}",
            "continuation": None,
            "block_count": 1,
            "total_runs": 1,
            "blocks": [
                SessionBlock(block_index=0, condition_order=[entry.condition_id], entries=[entry])
            ],
        },
    )
    return SessionPlan.model_validate(recovered.model_dump())


def _suffix_schema(plan: SessionPlan, entries: list[SessionEntry]) -> str:
    if plan.schema_version != "1.9.0" or any(
        task.post_question_context for entry in entries for task in entry.post_tasks
    ):
        return plan.schema_version
    if plan.ordering_policy == "saved_no_adjacent":
        return "1.8.0"
    if plan.randomization_seeds:
        return "1.7.0"
    return "1.6.0" if plan.ordering_policy else "1.5.0"


def build_continuation_session_plan(
    project_root: Path, record: InterruptedCondition,
) -> SessionPlan:
    """Start a separate visit at the first unfinished occurrence, without compiling."""
    if not record.can_continue:
        raise ValueError("No verified unfinished condition is available for continuation.")
    source = _continuation_source(project_root, record.execution_id, record.protocol_version_id)
    if (record.updated_at != source.updated_at or source.plan_sha256 != record.plan_sha256
            or source.participant_number != record.participant_number
            or source.participant_session_number != record.participant_session_number
            or record.resume_index != _resume_index(source)
            or source.continuation != record.continuation or source.stage != record.stage
            or source.accessible_colors != record.accessible_colors):
        raise ValueError("The recovery evidence changed. Refresh Interrupted Sessions.")
    session_id = f"continuation-{source.execution_id}-{uuid4().hex}"
    return _remaining_plan(project_root, source, session_id)


def _continuation_source(root: Path, parent: str, version: object) -> _Checkpoint:
    """Recheck just this execution. Never scan all visits on the launch path."""
    if not re.fullmatch("[0-9a-f]{32}", parent):
        raise ValueError("Invalid original execution.")
    path = resolve_project_relative_path(root, f"{_DIRECTORY}/{parent}.json")
    source = _bounded_read(path, _Checkpoint, limit=1024 * 1024)
    child = resolve_project_relative_path(root, f"{_DIRECTORY}/{_child_id(parent)}.json")
    active = current_version(root)
    if (source.execution_id != parent or source.state not in ("stopped", "interrupted", "running")
            or not _inactive(root, path) or child.exists() or child.with_suffix(".lock").exists()
            or not version or active is None or active.version_id != version
            or _frozen_protocol_version(root, source) != version):
        raise ValueError("Original visit unavailable or changed. Refresh Interrupted Sessions.")
    boundary = _resume_index(source)
    if boundary is None:
        raise ValueError("The original visit does not have a safe continuation boundary.")
    receipt = _bounded_read(resolve_project_relative_path(
        root, f"logs/acquisition/{parent}.acquisition-v1.json",
    ), AcquisitionEvidence)
    if (receipt.state == "completed" or receipt.recording.effective_backend == "null"
            or receipt.execution_id != parent or receipt.project_id != source.project_id
            or receipt.session_id != source.session_id
            or receipt.participant_number != source.participant_number
            or receipt.participant_session_number != source.participant_session_number
            or any(run.state != "completed" for run in receipt.runs[:boundary])
            or any(run.state != "not_started" for run in receipt.runs[len(source.started_run_ids):])
            or [(run.run_id, run.condition_id, run.condition_name) for run in receipt.runs]
            != [(run.run_id, run.condition_id, run.condition_name) for run in source.runs]):
        raise ValueError("Original recording evidence does not match the stopped session.")
    return source


def _remaining_plan(root: Path, source: _Checkpoint, session_id: str) -> SessionPlan:
    start = _resume_index(source)
    visit = source.participant_session_number
    plan = _original_plan(root, source)
    if start is None or visit is None or plan is None or plan.continuation != source.continuation:
        raise ValueError("The previous visit does not match the retained schedule.")
    previous = plan.continuation
    link = VisitContinuation(
        parent_execution_id=source.execution_id, parent_visit=visit,
        root_execution_id=previous.root_execution_id if previous else source.execution_id,
        original_offset=start + (previous.original_offset if previous else 0),
        repeat_tutorial=source.stage == "setup" and (not previous or previous.repeat_tutorial),
    )
    blocks: list[SessionBlock] = []
    entries = plan.ordered_entries()[start:]
    old_block = None
    for index, original in enumerate(entries):
        if original.global_order_index != start + index:
            raise ValueError("Original occurrence numbers are inconsistent.")
        if original.block_index != old_block:
            old_block = original.block_index
            blocks.append(SessionBlock(block_index=len(blocks)))
        block = blocks[-1]
        block.entries.append(original.model_copy(update={
            "global_order_index": index, "block_index": block.block_index,
            "index_within_block": len(block.entries),
        }))
        block.condition_order.append(original.condition_id)
    result = plan.model_copy(update={
        "session_id": session_id,
        "continuation": link, "blocks": blocks, "total_runs": len(entries),
        "block_count": len(blocks), "schema_version": _suffix_schema(plan, entries),
        "authored_task_flow": plan.authored_task_flow if any(
            entry.run_spec.scene_stream is not None for entry in entries
        ) else None,
    })
    return SessionPlan.model_validate(result.model_dump())


def verify_continuation(
    root: Path, plan: SessionPlan, *, participant: str, visit: int | None,
    version: object, accessible_colors: bool, recording: bool,
) -> None:
    link = plan.continuation
    if link is None:
        return
    source = _continuation_source(root, link.parent_execution_id, version)
    if (not recording or source.participant_number != participant
            or visit is None or visit <= link.parent_visit
            or source.accessible_colors != accessible_colors):
        raise ValueError(
            "Continuation requires the original participant, fixation color setting and "
            "protocol, with a new recording visit and no existing continuation."
        )
    if (not re.fullmatch(f"continuation-{source.execution_id}-[0-9a-f]{{32}}", plan.session_id)
            or plan != _remaining_plan(root, source, plan.session_id)):
        raise ValueError("Continuation must use the entire unchanged remaining schedule.")
