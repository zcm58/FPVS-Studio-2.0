"""Exercise the actual GUI coordinator methods with no Qt import or network."""

from __future__ import annotations

import ast
import logging
from contextlib import nullcontext
from dataclasses import dataclass, replace
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from typing import cast

import pytest
from pydantic import ValidationError

from fpvs_studio.core.compiler import CompileError, compile_session_plan
from fpvs_studio.core.data_sharing import (
    SharingProfile,
    SharingSettings,
    SharingStudyChoice,
    SharingStudyChoices,
    protocol_fingerprint,
)
from fpvs_studio.core.enums import EngineName
from fpvs_studio.core.library_origin import LibraryProjectOrigin, save_library_origin
from fpvs_studio.core.models import ProjectFile, ProjectRecordingSettings
from fpvs_studio.core.paths import filesystem_path, project_json_path
from fpvs_studio.core.project_config import export_project_config
from fpvs_studio.core.project_service import discover_project_roots
from fpvs_studio.core.randomization import needs_detection_draw, supports_independent_randomization
from fpvs_studio.data_sharing.client import DataSharingClient
from fpvs_studio.data_sharing.errors import (
    DataSharingCancelled,
    DataSharingError,
    PendingEnrollmentConflict,
)
from fpvs_studio.data_sharing.library_scope import validate_library_scope
from fpvs_studio.data_sharing.service import ComparisonView, ConditionAggregate, SharingView
from fpvs_studio.data_sharing.storage import (
    CaptureArchiveReview,
    ReviewedCapture,
    SharingStorageError,
    load_settings,
    save_settings,
)
from fpvs_studio.gui.document_runtime import DocumentRuntimeMixin
from fpvs_studio.gui.document_stimuli import DocumentStimulusMixin
from fpvs_studio.support.error_explanations import describe_error


class _StatusLabel:
    def __init__(self):
        self.tooltip = ""

    def setToolTip(self, text):
        self.tooltip = text


class _Signal:
    def __init__(self):
        self.callbacks = []

    def connect(self, callback):
        self.callbacks.append(callback)

    def emit(self, value=None):
        for callback in self.callbacks:
            callback() if value is None else callback(value)


class _Object:
    def __init__(self, _parent):
        pass


class _Timer(_Object):
    def __init__(self, parent):
        super().__init__(parent)
        self.timeout = _Signal()
        self.interval = None

    def setSingleShot(self, _value):
        pass

    def start(self, interval):
        self.interval = interval

    def stop(self):
        self.interval = None


@dataclass
class _Result:
    value: object = None
    error: Exception | None = None
    cancelled: bool = False


@dataclass(frozen=True)
class _StartupReportNotice:
    project_root: Path
    message: str
    library_comparison: str = ""
    is_project: bool = True


class _Job:
    def __init__(self, callback):
        self.callback = callback
        self.finished = _Signal()
        self.cancel_event = Event()
        self.done = False
        self.finish_on_shutdown = False

    def cancel(self):
        self.cancel_event.set()

    def run(self):
        assert not self.done
        self.done = True
        try:
            result = _Result(value=self.callback(lambda *_args: None, self.cancel_event))
        except Exception as error:
            result = _Result(error=error)
        self.finished.emit(result)


class _Lifecycle:
    def __init__(self):
        self.shutdown_started = _Signal()
        self.is_shutting_down = False
        self.jobs = []

    def start_task(self, callback, **kwargs):
        assert not self.is_shutting_down or kwargs.get("finish_on_shutdown")
        job = _Job(callback)
        job.finish_on_shutdown = kwargs.get("finish_on_shutdown", False)
        self.jobs.append(job)
        return job


class _Window:
    def __init__(self, root, project):
        self.document = SimpleNamespace(project_root=root, project=project)
        self.busy = False
        self.visible = True

    def isVisible(self):
        return self.visible

    def is_launch_busy(self):
        return self.busy


class _Backend:
    def __init__(self):
        self.view = SharingView(SharingSettings())
        self.calls = []

    def configured(self):
        return True

    def load_view(self, root, fingerprint, _cancel):
        self.calls.append(("load", root, fingerprint))
        return self.view

    def sync_project(
        self, root, fingerprint, _cancel, *, release_held=False, retry_profile=None,
        retry_offline=False, fetch_comparison=True,
    ):
        self.calls.append(("sync", root, fingerprint, release_held))
        return self.view

    def sync_startup_project(self, root, cancel):
        if cancel.is_set():
            raise DataSharingCancelled()
        self.calls.append(("startup", root))
        return self.view

    def set_sharing_enabled(self, root, enabled, fingerprint, _cancel):
        self.calls.append(("enable", root, enabled, fingerprint))
        self.view = replace(self.view, settings=self.view.settings.model_copy(
            update={"enabled": enabled},
        ))
        return self.view

    def enroll_project(self, *_args):
        pytest.fail("Opening a project must never enroll it")

    def enroll_library_project(self, *_args):
        pytest.fail("Opening a project must never enroll it")

    def discover_project_enrollments(self, root, fingerprint, _cancel):
        self.calls.append(("discover", root, fingerprint))
        return SharingStudyChoices(projects=())

    def archive_project(self, root, fingerprint, _cancel):
        self.calls.append(("archive", root, fingerprint))
        return self.view

    def review_captures_project(self, root, fingerprint, _cancel):
        self.calls.append(("review", root, fingerprint))
        return self.view

    def archive_captures_project(self, root, fingerprint, _cancel, *, review):
        self.calls.append(("archive_captures", root, review))
        return replace(self.view, capture_review=None)


def _coordinator(lifecycle, fingerprint, load_preferences):
    path = Path(__file__).resolve().parents[2] / "src/fpvs_studio/gui/data_sharing_controller.py"
    parsed = ast.parse(path.read_text(encoding="utf-8"))
    node = next(node for node in parsed.body if isinstance(node, ast.ClassDef))
    module = ast.Module(body=[
        ast.ImportFrom(module="__future__", names=[ast.alias(name="annotations")], level=0),
        node,
    ], type_ignores=[])
    namespace = {
        "QObject": _Object, "QTimer": _Timer, "update_lifecycle": lambda _app: lifecycle,
        "isValid": lambda _window: True, "protocol_fingerprint": fingerprint,
        "DataSharingCancelled": DataSharingCancelled, "UpdateTaskResult": _Result,
        "DataSharingError": DataSharingError, "replace": replace, "Event": Event,
        "PendingEnrollmentConflict": PendingEnrollmentConflict,
        "load_settings": load_preferences,
        "SharingView": SharingView, "ConditionAggregate": ConditionAggregate,
        "SharingProfile": SharingProfile, "DataSharingClient": DataSharingClient,
        "SharingStudyChoices": SharingStudyChoices,
        "ComparisonRow": lambda **values: SimpleNamespace(**values),
        "cast": cast, "_RETRY_LIMIT": 4, "_LOGGER": logging.getLogger(__name__),
        "_STOPPING_MESSAGE": "Stopping uploads…",
        "discover_project_roots": discover_project_roots,
        "filesystem_path": filesystem_path, "project_json_path": project_json_path,
        "Path": Path,
        "CaptureArchiveReview": CaptureArchiveReview,
        "StartupReportNotice": _StartupReportNotice,
        "describe_error": describe_error,
    }
    exec(compile(ast.fix_missing_locations(module), str(path), "exec"), namespace)
    return namespace["DataSharingController"]


@pytest.fixture
def state(sample_project, tmp_path):
    lifecycle, backend = _Lifecycle(), _Backend()
    fingerprints = []

    def fingerprint(project, root, *, cancelled):
        if cancelled():
            raise InterruptedError("Protocol hash cancelled.")
        fingerprints.append((project, root))
        return "a" * 64

    window = _Window(tmp_path, sample_project)
    current = [window]
    controller = _coordinator(lifecycle, fingerprint, lambda _root: backend.view.settings)(
        None, current_window=lambda: current[0], backend=backend,
    )
    return SimpleNamespace(
        controller=controller, lifecycle=lifecycle, backend=backend,
        window=window, current=current, fingerprints=fingerprints, root=tmp_path,
    )


def _profile():
    return SharingProfile(
        experiment_id="reviewed-study", experiment_version="1.0.0", protocol_sha256="a" * 64,
        title="Reviewed study", device_id="device-1",
    )


def _finish_jobs(state):
    for _ in range(20):
        job = next((job for job in state.lifecycle.jobs if not job.done), None)
        if job is None:
            return
        job.run()
    pytest.fail("Startup did not complete its bounded pass")


def test_startup_discovers_and_drains_unopened_projects_once(state):
    first = state.root / "study1"
    second = state.root / "group" / "study2"
    remembered = state.root.parent / "remembered"
    for root in (first, second, remembered):
        root.mkdir(parents=True)
        (root / "project.json").write_text("{}")
    notices = []
    state.controller._startup_notice = notices.append
    state.controller.startup(state.root, (first, remembered, state.root / "missing"))
    assert not state.backend.calls and state.controller._window is None
    _finish_jobs(state)
    assert state.backend.calls == [
        ("startup", root.resolve()) for root in (second, first, remembered)
    ]
    count = len(state.lifecycle.jobs)
    state.controller.startup(state.root, ())
    assert len(state.lifecycle.jobs) == count
    assert notices == []


def test_open_project_takes_priority_and_startup_resumes_after_run(state):
    (state.root / "project.json").write_text("{}")
    state.controller.startup(state.root, ())
    discovery = state.lifecycle.jobs[-1]
    state.controller.opened(state.window)
    assert discovery.cancel_event.is_set()
    discovery.run()
    project_job = state.lifecycle.jobs[-1]
    assert project_job is not discovery
    project_job.run()
    discovery = state.lifecycle.jobs[-1]
    discovery.run()
    startup_job = state.lifecycle.jobs[-1]
    launched = []
    state.window.busy = True
    state.controller.session_started(state.window, lambda: launched.append(True))
    assert startup_job.cancel_event.is_set() and not launched
    startup_job.run()
    assert launched == [True] and state.controller._job is None
    assert not any(call[0] == "startup" for call in state.backend.calls)
    state.window.busy = False
    state.controller.session_completed(state.window)
    _finish_jobs(state)
    assert state.backend.calls[-1][0] == "load"  # Current off document uses its own guarded job.


def test_startup_for_open_project_hashes_unsaved_snapshot_without_comparison(state):
    state.backend.view = SharingView(SharingSettings(enabled=True, profile=_profile()))
    (state.root / "project.json").write_text("{}")
    state.controller.opened(state.window)
    state.lifecycle.jobs[-1].run()
    edited = state.window.document.project.model_copy(deep=True)
    edited.settings.protocol.base_hz = 7.0
    state.window.document.project = edited
    calls = []

    def sync(root, fingerprint, cancel, **options):
        calls.append(options)
        return state.backend.view

    state.backend.sync_project = sync
    state.controller.startup(state.root, ())
    _finish_jobs(state)
    assert state.fingerprints[-1][0] is not edited
    assert state.fingerprints[-1][0].settings.protocol.base_hz == 7.0
    assert calls == [{
        "release_held": False, "retry_profile": None, "retry_offline": True,
        "fetch_comparison": False,
    }]
    assert not any(call[0] == "startup" for call in state.backend.calls)


def test_shutdown_cancels_startup_and_never_starts_more_jobs(state):
    notices = []
    state.controller._startup_notice = notices.append
    (state.root / "project.json").write_text("{}")
    state.controller.startup(state.root, ())
    state.lifecycle.is_shutting_down = True
    state.lifecycle.shutdown_started.emit()
    job = state.lifecycle.jobs[-1]
    assert job.cancel_event.is_set()
    job.run()
    assert len(state.lifecycle.jobs) == 1 and not state.backend.calls
    assert notices == []


def test_startup_aggregates_project_issues_after_all_other_projects_continue(state):
    for name in ("study1", "study2"):
        folder = state.root / name
        folder.mkdir()
        (folder / "project.json").write_text("{}")
    notices, calls = [], []
    state.controller._startup_notice = notices.append

    def startup(root, cancel):
        calls.append(root)
        if root.name == "study1":
            raise ValueError("Malformed local report; retained for review")
        return SharingView(SharingSettings(enabled=True, profile=_profile()),
                           status="waiting_connection", pending_count=1)

    state.backend.sync_startup_project = startup
    state.controller.startup(state.root, ())
    state.lifecycle.jobs[-1].run()  # Discovery.
    state.lifecycle.jobs[-1].run()  # The first issue must not interrupt the pass.
    assert notices == []
    _finish_jobs(state)
    assert [root.name for root in calls] == ["study1", "study2"]
    assert len(notices) == 1
    assert [(notice.project_root, notice.message) for notice in notices[0]] == [
        (state.root / "study1", "Could not check saved reports. See the Studio log for details."),
        (state.root / "study2", "Waiting for connection. Studio will retry on its next launch."),
    ]
    state.controller._run_pending()
    state.controller.startup(state.root, ())
    assert len(notices) == 1
    assert state.controller.dialog is None


def test_startup_notice_distinguishes_same_named_project_folders(state):
    first = state.root / "lab-a" / "Repeated study"
    second = state.root / "lab-b" / "Repeated study"
    for root in (first, second):
        root.mkdir(parents=True)
        (root / "project.json").write_text("{}")
    state.backend.view = SharingView(
        SharingSettings(enabled=True, profile=_profile()), error="Review saved report identity.",
    )
    notices = []
    state.controller._startup_notice = notices.append
    state.controller.startup(state.root, ())
    _finish_jobs(state)
    assert len(notices) == 1
    assert {notice.project_root for notice in notices[0]} == {first, second}
    assert len(notices[0]) == 2
    assert all(notice.message == "Review saved report identity." for notice in notices[0])


def test_startup_pending_notice_retains_its_project_identity(state):
    project_root = state.root / "Pending study"
    project_root.mkdir()
    (project_root / "project.json").write_text("{}")
    state.backend.view = SharingView(
        SharingSettings(enabled=True, profile=_profile()), pending_count=2,
    )
    notices = []
    state.controller._startup_notice = notices.append
    state.controller.startup(state.root, ())
    _finish_jobs(state)
    assert notices == [(_StartupReportNotice(
        project_root, "Saved reports are pending. Studio will retry on its next launch.",
    ),)]


def test_fresh_launch_reminds_until_acknowledged_and_respects_off_or_held(state):
    root = state.root / "Saved study"
    root.mkdir()
    (root / "project.json").write_text("{}")
    enabled = SharingSettings(enabled=True, profile=_profile())
    notices = []
    for settings, status, pending, held in (
        (enabled, "waiting_connection", 1, 0), (enabled, "waiting_connection", 1, 0),
        (enabled, "uploaded", 0, 0), (enabled, "ready", 0, 1),
        (SharingSettings(profile=_profile()), "off", 1, 0),
    ):
        state.backend.view = SharingView(
            settings, status=status, pending_count=pending, held_count=held,
        )
        controller = type(state.controller)(
            None, current_window=lambda: None, backend=state.backend, startup_notice=notices.append,
        )
        controller.startup(state.root, ())
        _finish_jobs(state)
        controller.startup(state.root, ())
        _finish_jobs(state)
    assert len(notices) == 2
    assert all(len(group) == 1 and group[0].project_root == root for group in notices)


def test_startup_notice_only_routes_verified_conflicts_to_library(state):
    view = SharingView(
        SharingSettings(enabled=True, profile=_profile()), status="protocol_mismatch",
        error="Diagnostic wording may change.", conflicting_library_link=("local", "2.0.0"),
    )
    controller = state.controller
    controller._report_startup_view(state.root, view)
    notice = controller._startup_notices[state.root]
    assert "local" in notice.library_comparison and "2.0.0" in notice.library_comparison
    assert "reviewed-study" in notice.library_comparison and "1.0.0" in notice.library_comparison
    controller._report_startup_view(state.root, replace(view, conflicting_library_link=None))
    assert not controller._startup_notices[state.root].library_comparison


def test_startup_discovery_error_identifies_the_root_folder(state, monkeypatch):
    def fail_discovery(*_args, **_kwargs):
        raise OSError("Project root is unavailable")

    monkeypatch.setitem(
        state.controller._resume_startup.__globals__, "discover_project_roots", fail_discovery,
    )
    notices = []
    state.controller._startup_notice = notices.append
    state.controller.startup(state.root, ())
    _finish_jobs(state)
    assert notices == [(_StartupReportNotice(
        state.root,
        "Could not check projects under this root folder. See the Studio log for details.",
        is_project=False,
    ),)]
    assert not state.backend.calls


def test_startup_notice_waits_until_canceled_project_resumes_after_presentation(state):
    for name in ("study1", "study2"):
        project_root = state.root / name
        project_root.mkdir()
        (project_root / "project.json").write_text("{}")
    state.controller._window = state.window
    state.backend.view = SharingView(
        SharingSettings(enabled=True, profile=_profile()), error="Saved report needs review.",
    )
    notices = []
    state.controller._startup_notice = notices.append
    state.controller.startup(state.root, ())
    state.lifecycle.jobs[-1].run()  # Discovery.
    state.lifecycle.jobs[-1].run()  # First project has an issue; second is queued.
    pending_project = state.lifecycle.jobs[-1]
    state.window.busy = True
    launched = []
    state.controller.session_started(state.window, lambda: launched.append(True))
    assert pending_project.cancel_event.is_set() and not launched
    pending_project.run()
    assert launched == [True]
    assert notices == [] and state.controller._job is None
    state.window.busy = False
    state.controller.session_completed(state.window)
    _finish_jobs(state)
    assert len(notices) == 1
    assert {notice.project_root for notice in notices[0]} == {
        state.root / "study1", state.root / "study2",
    }
    state.controller._run_pending()
    assert len(notices) == 1


def test_startup_error_for_open_project_keeps_its_project_identity(state):
    state.backend.view = SharingView(SharingSettings(enabled=True, profile=_profile()))
    (state.root / "project.json").write_text("{}")
    state.controller.opened(state.window)
    state.lifecycle.jobs[-1].run()

    def fail_sync(*_args, **_kwargs):
        raise SharingStorageError("Saved report metadata is malformed")

    state.backend.sync_project = fail_sync
    notices = []
    state.controller._startup_notice = notices.append
    state.controller.startup(state.root, ())
    _finish_jobs(state)
    assert notices == [(_StartupReportNotice(
        state.root, "Could not check saved reports. See the Studio log for details.",
    ),)]


def test_opening_unenrolled_experiment_reads_without_activation(state):
    state.controller.opened(state.window)
    assert state.backend.calls == []
    state.lifecycle.jobs[-1].run()
    assert [call[0] for call in state.backend.calls] == ["load"]
    assert not state.controller._view.settings.enabled
    assert state.controller._retry_timer.interval is None
    assert state.fingerprints == []
    launched = []
    state.window.busy = True
    state.controller.session_started(state.window, lambda: launched.append(True))
    assert launched == [True]


@pytest.mark.parametrize("operation", ["load", "sync", "retry"])
def test_default_off_reads_skip_hashing_and_network(state, operation):
    state.controller.opened(state.window)
    state.lifecycle.jobs[-1].run()
    state.controller._request(operation)
    state.lifecycle.jobs[-1].run()
    assert state.fingerprints == []
    assert [call[0] for call in state.backend.calls] == ["load", "load"]
    assert all(call[2] == "" for call in state.backend.calls)


def test_explicit_connect_hashes_protocol_without_automatic_enable(state):
    state.controller.opened(state.window)
    state.lifecycle.jobs[-1].run()

    def enroll(root, project_id, fingerprint, _cancel):
        state.backend.calls.append(("connect", root, project_id, fingerprint))
        state.backend.view = SharingView(SharingSettings(profile=_profile()))
        return state.backend.view

    state.backend.enroll_library_project = enroll
    state.controller._request("connect", "01234567-89ab-cdef-0123-456789abcdef")
    state.lifecycle.jobs[-1].run()
    assert len(state.fingerprints) == 1
    assert state.backend.calls[-1] == (
        "connect", state.root, "01234567-89ab-cdef-0123-456789abcdef", "a" * 64,
    )
    assert not state.controller._view.settings.enabled
    assert all(call[0] != "sync" for call in state.backend.calls)


@pytest.mark.parametrize("count", [0, 1, 2])
def test_explicit_study_discovery_hashes_without_enrolling_or_enabling(state, count):
    state.controller.opened(state.window)
    _finish_jobs(state)
    choices = SharingStudyChoices(projects=tuple(
        SharingStudyChoice(
            project_id=f"01234567-89ab-cdef-0123-{index:012d}",
            title=f"Study {index}", experiment_id="experiment", experiment_version="1.0",
            protocol_sha256="a" * 64,
        ) for index in range(count)
    ))
    state.backend.discover_project_enrollments = lambda *_args: choices
    state.controller._request("discover")
    _finish_jobs(state)
    assert len(state.fingerprints) == 1
    assert state.controller._studies == choices
    assert not state.controller._view.settings.enabled
    assert state.controller._view.settings.profile is None
    assert not any(call[0] == "sync" for call in state.backend.calls)


@pytest.mark.parametrize("interruption", ["cancel", "switch-project", "edit-project", "error"])
def test_interrupted_discovery_never_leaves_stale_study_choices(state, interruption):
    state.controller.opened(state.window)
    _finish_jobs(state)
    selections = []
    state.controller.dialog = SimpleNamespace(
        status_label=_StatusLabel(),
        set_state=lambda **_values: None, set_project_url=lambda _url: None,
        set_comparison=lambda *_args, **_values: None, set_busy=lambda *_args: None,
        set_studies=selections.append, hide=lambda: None, deleteLater=lambda: None,
    )

    def discover(*_args):
        if interruption == "error":
            raise DataSharingError("Open Lab access to reconnect.", code="library_authorization")
        if interruption == "cancel":
            state.controller._job.cancel()
        elif interruption == "edit-project":
            state.window.document.project = state.window.document.project.model_copy(deep=True)
        elif interruption == "switch-project":
            replacement = _Window(state.root / "replacement", state.window.document.project)
            state.current[0] = replacement
            state.controller.opened(replacement)
        return SharingStudyChoices(projects=())

    state.backend.discover_project_enrollments = discover
    state.controller._request("discover")
    _finish_jobs(state)
    assert state.controller._studies is None
    assert all(not items for items in selections)
    assert state.controller._view.settings.profile is None


def test_enrolled_project_refresh_uses_existing_results_access_without_library_lookup(state):
    state.backend.view = SharingView(SharingSettings(profile=_profile(), enabled=True))
    state.controller.opened(state.window)
    _finish_jobs(state)
    state.controller._request("discover")
    _finish_jobs(state)
    assert not any(call[0] == "discover" for call in state.backend.calls)
    assert state.backend.calls[-1][0] == "sync"


def test_lab_access_action_reuses_library_without_creating_a_results_request(state):
    state.controller.opened(state.window)
    _finish_jobs(state)
    calls = []
    state.controller._lab_access = lambda: calls.append("library")
    state.controller.dialog = SimpleNamespace()
    jobs = len(state.lifecycle.jobs)
    state.controller._action("lab_access")
    assert calls == ["library"]
    assert len(state.lifecycle.jobs) == jobs


def test_retry_click_keeps_held_reports_for_a_newly_connected_study(state):
    from unittest.mock import Mock
    from uuid import uuid4

    from tests.unit.test_data_sharing_client import report
    from tests.unit.test_data_sharing_service import client

    from fpvs_studio.data_sharing.service import sync_project
    from fpvs_studio.data_sharing.storage import list_records, queue_report

    old = _profile().model_copy(update={"project_id": str(uuid4())})
    state.backend.view = SharingView(SharingSettings(profile=old, enabled=True))
    state.controller.opened(state.window)
    _finish_jobs(state)
    state.controller.dialog = Mock()
    state.controller._action("retry")

    new = old.model_copy(update={"project_id": str(uuid4())})
    save_settings(state.root, SharingSettings(profile=new, enabled=False))
    queued = queue_report(state.root, report().model_copy(update={
        "experiment_id": new.experiment_id, "experiment_version": new.experiment_version,
    }), project_id=new.project_id)
    new_settings = SharingSettings(profile=new, enabled=True)
    save_settings(state.root, new_settings)
    state.backend.view = SharingView(new_settings)
    backend = client(lambda *_: pytest.fail("Retry for the previous study cannot send reports"))
    state.backend.sync_project = lambda *args, **kwargs: sync_project(
        *args, **kwargs, client=backend,
    )
    _finish_jobs(state)
    assert state.controller._view.settings == new_settings
    assert list_records(state.root) == (queued,)


@pytest.mark.parametrize(
    "decision", ["decline", "confirm", "retry-conflict", "switch-project", "edit-project"],
)
def test_pending_connection_reset_requires_confirmation_and_current_project(state, decision):
    state.controller.opened(state.window)
    state.lifecycle.jobs[-1].run()
    requests, questions = [], []

    def enroll(root, project_id, fingerprint, _cancel, **kwargs):
        requests.append((root, project_id, fingerprint, kwargs))
        if len(requests) == 1 or decision == "retry-conflict":
            raise PendingEnrollmentConflict("b" * 64)
        state.backend.view = SharingView(SharingSettings(profile=_profile()))
        return state.backend.view

    def confirm(project_id):
        questions.append(project_id)
        if decision == "switch-project":
            replacement = _Window(state.root / "replacement", state.window.document.project)
            state.current[0] = replacement
            state.controller.opened(replacement)
        elif decision == "edit-project":
            state.window.document.project = state.window.document.project.model_copy(deep=True)
        return decision != "decline"

    state.backend.enroll_library_project = enroll
    state.controller.dialog = SimpleNamespace(
        status_label=_StatusLabel(),
        set_state=lambda **_values: None, set_project_url=lambda _url: None,
        set_comparison=lambda *_args, **_values: None, set_busy=lambda *_args: None,
        confirm_pending_connection_reset=confirm, study_title=lambda: "Shared study · 1.0",
        set_studies=lambda _studies: None,
        hide=lambda: None, deleteLater=lambda: None,
    )
    project_id = "01234567-89ab-cdef-0123-456789abcdef"
    state.controller._request("connect", project_id)
    state.lifecycle.jobs[-1].run()
    assert questions == ["Shared study · 1.0"]
    _finish_jobs(state)
    assert len(requests) == (2 if decision in {"confirm", "retry-conflict"} else 1)
    if decision == "confirm":
        assert requests[-1] == (state.root, project_id, "a" * 64, {
            "reset_pending_credential_sha256": "b" * 64,
        })
        assert not state.controller._view.settings.enabled


def test_enabling_syncs_then_optout_cancels_and_outranks_queued_refresh(state):
    state.backend.view = SharingView(SharingSettings(profile=_profile()))
    state.controller.opened(state.window)
    state.lifecycle.jobs[-1].run()
    state.controller._enable(True)
    state.lifecycle.jobs[-1].run()
    assert [call[0] for call in state.backend.calls][-2:] == ["enable", "sync"]
    state.controller._request("sync")
    pending = state.lifecycle.jobs[-1]
    state.controller._enable(False)
    off_job = state.lifecycle.jobs[-1]
    assert pending.cancel_event.is_set()
    state.controller.session_completed(state.window)
    assert state.controller._off_job is off_job
    fingerprint_count = len(state.fingerprints)
    off_job.run()
    assert len(state.fingerprints) == fingerprint_count  # Opt-out never hashes stimuli.
    assert state.backend.calls[-1][0:3] == ("enable", state.root, False)
    assert not state.backend.view.settings.enabled
    sync_calls = sum(call[0] == "sync" for call in state.backend.calls)
    pending.run()
    state.lifecycle.jobs[-1].run()
    assert sum(call[0] == "sync" for call in state.backend.calls) == sync_calls


def test_worker_captures_project_and_rejects_old_result_after_edit(state):
    state.backend.view = SharingView(SharingSettings(profile=_profile()))
    state.controller.opened(state.window)
    original = state.window.document.project
    state.window.document.project = original.model_copy(deep=True)
    state.lifecycle.jobs[-1].run()
    captured, root = state.fingerprints[0]
    assert captured == original and captured is not original
    assert root == state.root
    assert state.controller._view is None
    assert len(state.lifecycle.jobs) == 2
    state.lifecycle.jobs[-1].run()
    assert state.controller._view is state.backend.view


def test_project_edit_cannot_replace_queued_optout_with_a_read(state):
    state.backend.view = SharingView(SharingSettings(profile=_profile(), enabled=True))
    state.controller.opened(state.window)
    state.lifecycle.jobs[-1].run()
    state.controller._request("sync")
    pending = state.lifecycle.jobs[-1]
    state.controller._enable(False)
    off_job = state.lifecycle.jobs[-1]
    state.window.document.project = state.window.document.project.model_copy(deep=True)
    pending.run()
    off_job.run()
    assert state.backend.calls[-1][0:3] == ("enable", state.root, False)
    assert not state.backend.view.settings.enabled


@pytest.mark.parametrize("busy", [False, True])
@pytest.mark.parametrize("transition", ["close", "cancel", "project_handoff", "shutdown"])
def test_requested_optout_survives_all_lifecycle_transitions(state, busy, transition):
    state.backend.view = SharingView(SharingSettings(profile=_profile(), enabled=True))
    state.controller.opened(state.window)
    state.lifecycle.jobs[-1].run()
    previous_sync_count = sum(call[0] == "sync" for call in state.backend.calls)
    if busy:
        state.controller._request("sync")
    state.controller._enable(False)
    off_job = state.lifecycle.jobs[-1]
    assert off_job.finish_on_shutdown
    if transition == "close":
        state.controller._close()
    elif transition == "cancel":
        state.controller._action("cancel")
    elif transition == "project_handoff":
        replacement = _Window(state.root / "replacement", state.window.document.project)
        state.current[0] = replacement
        state.controller.opened(replacement)
    else:
        state.lifecycle.is_shutting_down = True
        state.lifecycle.shutdown_started.emit()
    # Even general job cancellation cannot cancel the requested local settings save.
    off_job.cancel()
    off_job.run()
    assert ("enable", state.root, False, "a" * 64) in state.backend.calls
    assert not state.backend.view.settings.enabled
    for _ in range(10):
        unfinished = next((job for job in state.lifecycle.jobs if not job.done), None)
        if unfinished is None:
            break
        unfinished.run()
    assert not any(not job.done for job in state.lifecycle.jobs)
    assert sum(call[0] == "sync" for call in state.backend.calls) == previous_sync_count


@pytest.mark.parametrize("visible_dialog", [False, True])
def test_optout_write_failure_is_actionable_and_logged(state, caplog, visible_dialog):
    state.backend.view = SharingView(SharingSettings(profile=_profile(), enabled=True))
    state.controller.opened(state.window)
    state.lifecycle.jobs[-1].run()
    statuses = []
    if visible_dialog:
        state.controller.dialog = SimpleNamespace(
            status_label=_StatusLabel(),
            set_state=lambda **values: statuses.append(values["status"]),
            set_project_url=lambda _url: None,
            set_comparison=lambda *_args, **_values: None,
            set_busy=lambda _busy, message="": statuses.append(message),
            enabled_checkbox=SimpleNamespace(setEnabled=lambda _value: None),
        )

    def fail(*_args):
        raise OSError("The settings folder is read-only.")

    state.backend.set_sharing_enabled = fail
    state.controller._enable(False)
    state.lifecycle.jobs[-1].run()
    assert "Could not finish disabling experiment sharing" in caplog.text
    assert state.backend.view.settings.enabled
    if visible_dialog:
        assert any("Could not turn sharing off" in status for status in statuses)
        assert "The settings folder is read-only." in state.controller.dialog.status_label.tooltip


def test_durable_off_is_shown_when_postsave_history_read_fails(state, caplog):
    state.backend.view = SharingView(SharingSettings(profile=_profile(), enabled=True))
    state.controller.opened(state.window)
    state.lifecycle.jobs[-1].run()

    def persisted_then_failed(*_args):
        state.backend.view = replace(
            state.backend.view,
            settings=state.backend.view.settings.model_copy(update={"enabled": False}),
        )
        raise OSError("Upload history is malformed.")

    state.backend.set_sharing_enabled = persisted_then_failed
    state.controller._enable(False)
    state.lifecycle.jobs[-1].run()
    assert not state.controller._view.settings.enabled
    assert "Sharing is off, but upload history needs review" in state.controller._view.error
    assert "Could not finish disabling experiment sharing" in caplog.text


@pytest.mark.parametrize("operation", ["load", "enable"])
def test_repaired_history_clears_old_optout_error_only_for_accepted_result(state, operation):
    state.backend.view = SharingView(SharingSettings(profile=_profile(), enabled=True))
    state.controller.opened(state.window)
    state.lifecycle.jobs[-1].run()
    rendered = []
    state.controller.dialog = SimpleNamespace(
        status_label=_StatusLabel(),
        set_state=lambda **values: rendered.append(values),
        set_project_url=lambda _url: None,
        set_comparison=lambda *_args, **_values: None,
        set_busy=lambda *_args: None,
        enabled_checkbox=SimpleNamespace(setEnabled=lambda _value: None),
    )
    set_enabled = state.backend.set_sharing_enabled

    def persisted_then_failed(*_args):
        state.backend.view = replace(
            state.backend.view,
            settings=state.backend.view.settings.model_copy(update={"enabled": False}),
        )
        raise OSError("Upload history is malformed.")

    state.backend.set_sharing_enabled = persisted_then_failed
    state.controller._enable(False)
    state.lifecycle.jobs[-1].run()
    error = state.controller._off_error
    assert "Sharing is off, but upload history needs review" in error

    state.backend.set_sharing_enabled = set_enabled
    state.backend.view = replace(
        state.backend.view, status="ready" if operation == "enable" else "off",
    )
    state.controller._request("load")
    canceled = state.lifecycle.jobs[-1]
    canceled.cancel()
    canceled.run()
    assert state.controller._off_error == error
    assert rendered[-1]["status"] == describe_error("Experiment Sharing", error)
    assert rendered[-1]["status"].startswith("Sharing is off")
    assert error in state.controller.dialog.status_label.tooltip

    state.controller._request(operation, True if operation == "enable" else None)
    state.lifecycle.jobs[-1].run()
    assert state.controller._off_error == ""
    assert rendered[-1]["enabled"] is (operation == "enable")
    assert "needs review" not in rendered[-1]["status"]
    assert rendered[-1]["status"] == (
        "Sharing is enabled. New eligible sessions will be reported automatically."
        if operation == "enable" else "Sharing is off. Unsent reports are paused."
    )
    assert "Upload history is malformed." not in state.controller.dialog.status_label.tooltip


def test_launch_gate_waits_for_canceled_network_job_then_resumes(state):
    state.controller.opened(state.window)
    state.lifecycle.jobs[-1].run()
    state.controller._request("sync")
    job = state.lifecycle.jobs[-1]
    launched = []
    state.window.busy = True
    state.controller.session_started(state.window, lambda: launched.append(True))
    assert job.cancel_event.is_set()
    assert launched == []
    count = len(state.lifecycle.jobs)
    state.controller._request("sync")
    assert len(state.lifecycle.jobs) == count
    job.run()
    assert launched == [True]
    assert state.controller._job is None


def test_launch_interrupts_hash_without_upload_and_releases_gate(state):
    state.backend.view = SharingView(SharingSettings(profile=_profile(), enabled=True))
    state.controller.opened(state.window)
    launched = []

    def interrupted_hash(_project, _root, *, cancelled):
        state.window.busy = True
        state.controller.session_started(state.window, lambda: launched.append(True))
        assert cancelled()
        assert launched == []
        raise InterruptedError("Protocol verification cancelled.")

    state.controller._request.__func__.__globals__["protocol_fingerprint"] = interrupted_hash
    state.lifecycle.jobs[-1].run()
    assert launched == [True]
    assert state.backend.calls == []
    assert state.controller._job is None
    assert state.controller._view is None
    assert state.controller._retry_timer.interval is None


def test_launch_gate_is_immediate_when_idle_and_never_resumes_after_shutdown(state):
    state.controller.opened(state.window)
    state.lifecycle.jobs[-1].run()
    launched = []
    state.controller.session_started(state.window, lambda: launched.append("idle"))
    assert launched == ["idle"]
    state.controller._request("sync")
    job = state.lifecycle.jobs[-1]
    state.window.busy = True
    state.controller.session_started(state.window, lambda: launched.append("closing"))
    state.lifecycle.is_shutting_down = True
    state.lifecycle.shutdown_started.emit()
    job.run()
    assert launched == ["idle"]


@pytest.mark.parametrize("network_running", [False, True])
@pytest.mark.parametrize("completion_order", ["off_first", "network_first"])
def test_launch_waits_for_durable_optout_and_any_network_job(
    state, network_running, completion_order,
):
    state.backend.view = SharingView(SharingSettings(profile=_profile(), enabled=True))
    state.controller.opened(state.window)
    state.lifecycle.jobs[-1].run()
    network_job = None
    if network_running:
        state.controller._request("sync")
        network_job = state.lifecycle.jobs[-1]
    state.controller._enable(False)
    off_job = state.lifecycle.jobs[-1]
    state.controller._close()  # Closing the modeless dialog must retain the durable opt-out.
    launched = []
    state.window.busy = True
    state.controller.session_started(state.window, lambda: launched.append(True))
    assert not launched and state.backend.view.settings.enabled
    jobs = [off_job] + ([network_job] if network_job is not None else [])
    if completion_order == "network_first":
        jobs.reverse()
    for job in jobs[:-1]:
        job.run()
        assert not launched
    jobs[-1].run()
    assert launched == [True] and not state.backend.view.settings.enabled


def test_shutdown_during_optout_launch_wait_never_starts_presentation(state):
    state.backend.view = SharingView(SharingSettings(profile=_profile(), enabled=True))
    state.controller.opened(state.window)
    state.lifecycle.jobs[-1].run()
    state.controller._enable(False)
    off_job = state.lifecycle.jobs[-1]
    launched = []
    state.window.busy = True
    state.controller.session_started(state.window, lambda: launched.append(True))
    state.lifecycle.is_shutting_down = True
    state.lifecycle.shutdown_started.emit()
    off_job.run()
    assert not launched and not state.backend.view.settings.enabled


def test_project_handoff_cancels_old_job_and_uses_new_root(state, tmp_path):
    state.controller.opened(state.window)
    old_job = state.lifecycle.jobs[-1]
    replacement = _Window(tmp_path / "replacement", state.window.document.project)
    state.current[0] = replacement
    state.controller.opened(replacement)
    assert old_job.cancel_event.is_set()
    old_job.run()
    assert state.backend.calls == []
    state.lifecycle.jobs[-1].run()
    assert state.backend.calls[0][1] == replacement.document.project_root


def test_launch_and_shutdown_cancel_work_and_bound_retry(state):
    state.backend.view = SharingView(
        SharingSettings(profile=_profile(), enabled=True), pending_count=1,
    )
    state.controller.opened(state.window)
    state.lifecycle.jobs[-1].run()
    assert state.controller._retry_timer.interval == 60000
    state.controller._request("sync")
    job = state.lifecycle.jobs[-1]
    state.window.busy = True
    state.controller.session_started(state.window)
    assert job.cancel_event.is_set()
    assert state.controller._retry_timer.interval is None
    count = len(state.lifecycle.jobs)
    state.controller._retry()
    assert len(state.lifecycle.jobs) == count
    job.run()
    state.window.busy = False
    state.controller._retries = 4
    state.controller._schedule_retry()
    assert state.controller._retry_timer.interval is None
    state.lifecycle.is_shutting_down = True
    state.lifecycle.shutdown_started.emit()
    state.controller.session_completed(state.window)
    assert len(state.lifecycle.jobs) == count


def test_metric_uses_backend_accuracy_and_exposes_denominators(state):
    row = ConditionAggregate("condition-1", "Condition", 100, 90, 10, 220.0, 90.0, 3)
    assert state.controller._metric(row, shared=True) == (
        "90.0%\n90 hits / 100 targets · 10 sessions · 3 enrollments"
    )
    assert state.controller._metric(replace(row, eligible=False), shared=True) == (
        "Not enough compatible reference data"
    )


def test_archiving_is_explicit_local_work_without_hashing_or_network(state):
    state.controller.opened(state.window)
    state.lifecycle.jobs[-1].run()
    fingerprint_count = len(state.fingerprints)
    state.controller._request("archive")
    state.lifecycle.jobs[-1].run()
    assert len(state.fingerprints) == fingerprint_count
    assert state.backend.calls[-1] == ("archive", state.root, "")
    assert all(call[0] != "sync" for call in state.backend.calls)


def test_archiving_keeps_comparison_for_the_retained_latest_session(state):
    remote = ComparisonView(
        "available", "reviewed-study", "1.0.0", "a" * 64, (), 10, 3, "",
    )
    state.backend.view = SharingView(
        SharingSettings(profile=_profile()), latest_completed_at="2026-10-05T15:00:00Z",
        remote=remote,
    )
    state.controller.opened(state.window)
    state.lifecycle.jobs[-1].run()
    state.backend.view = replace(state.backend.view, remote=None)
    state.controller._request("archive")
    state.lifecycle.jobs[-1].run()
    assert state.controller._view.remote is remote


@pytest.mark.parametrize("confirmed", [False, True])
def test_capture_archive_requires_explicit_confirmation_of_reviewed_snapshot(state, confirmed):
    review = CaptureArchiveReview(state.root.resolve(), (ReviewedCapture("synthetic-id", "a" * 64,
                                                                         "incomplete_session"),))
    state.backend.view = SharingView(SharingSettings(), capture_review=review)
    state.controller.opened(state.window)
    state.lifecycle.jobs[-1].run()
    reviewed = []
    state.controller.dialog = SimpleNamespace(
        status_label=_StatusLabel(),
        set_state=lambda **_values: None, set_project_url=lambda _url: None,
        set_comparison=lambda *_args, **_values: None, set_busy=lambda *_args: None,
        confirm_capture_archive=lambda value: reviewed.append(value) or confirmed,
    )
    fingerprints = len(state.fingerprints)
    state.controller._request("review")
    state.lifecycle.jobs[-1].run()
    assert reviewed == [review] and len(state.fingerprints) == fingerprints
    assert not any(call[0] == "archive_captures" for call in state.backend.calls)
    if confirmed:
        state.lifecycle.jobs[-1].run()
        assert state.backend.calls[-1] == ("archive_captures", state.root, review)
    assert not any(call[0] == "sync" for call in state.backend.calls)


def test_capture_review_project_handoff_cannot_archive_in_another_project(state):
    review = CaptureArchiveReview(state.root.resolve(), (ReviewedCapture("synthetic-id", "a" * 64,
                                                                         "incomplete_session"),))
    state.backend.view = SharingView(SharingSettings(), capture_review=review)
    state.controller.opened(state.window)
    state.lifecycle.jobs[-1].run()

    def switch_project(_review):
        replacement = _Window(state.root / "replacement", state.window.document.project)
        state.current[0] = replacement
        state.controller.opened(replacement)
        return True

    state.controller.dialog = SimpleNamespace(
        status_label=_StatusLabel(),
        set_state=lambda **_values: None, set_project_url=lambda _url: None,
        set_comparison=lambda *_args, **_values: None, set_busy=lambda *_args: None,
        confirm_capture_archive=switch_project, hide=lambda: None, deleteLater=lambda: None,
    )
    state.controller._request("review")
    state.lifecycle.jobs[-1].run()
    state.lifecycle.jobs[-1].run()
    assert not any(call[0] == "archive_captures" for call in state.backend.calls)


@pytest.mark.parametrize("mismatch", ["experiment_id", "experiment_version", "protocol_sha256"])
def test_comparison_never_renders_unrelated_experiment_version_or_protocol(state, mismatch):
    row = ConditionAggregate("condition-1", "Condition", 100, 90, 10, 220.0, 90.0, 3)
    remote = ComparisonView(
        "available", "reviewed-study", "1.0.0", "a" * 64, (row,), 10, 3, "",
    )
    remote = replace(remote, **{mismatch: "b" * 64 if mismatch == "protocol_sha256" else "other"})
    state.controller._protocol = "a" * 64
    state.controller._view = SharingView(
        SharingSettings(profile=_profile(), enabled=True), local_conditions=(row,), remote=remote,
    )
    renders = []
    state.controller.dialog = SimpleNamespace(
        status_label=_StatusLabel(),
        set_state=lambda **_values: None, set_busy=lambda *_values: None,
        set_project_url=lambda _url: None,
        set_comparison=lambda rows, **values: renders.append((rows, values)),
    )
    state.controller._render()
    assert renders[0][0][0].shared == "Not enough compatible reference data"
    assert "does not match" in renders[0][1]["notice"]
    assert "requires at least" not in renders[0][1]["notice"]
    assert "does not measure EEG quality" in renders[0][1]["details"]


@pytest.mark.parametrize("message", ["", "Not enough compatible reference data."])
def test_comparison_keeps_cohort_rules_separate_from_current_notice(state, message):
    row = ConditionAggregate("condition-1", "Condition", 100, 90, 10, 220.0, 90.0, 3)
    remote = ComparisonView(
        "available", "reviewed-study", "1.0.0", "a" * 64, (row,), 24, 4, message,
    )
    state.controller._protocol = "a" * 64
    state.controller._view = SharingView(
        SharingSettings(profile=_profile(), enabled=True), local_conditions=(row,), remote=remote,
        latest_completed_at="2026-10-08T15:00:00Z",
    )
    renders = []
    state.controller.dialog = SimpleNamespace(
        status_label=_StatusLabel(),
        set_state=lambda **_values: None, set_busy=lambda *_values: None,
        set_project_url=lambda _url: None,
        set_comparison=lambda rows, **values: renders.append((rows, values)),
    )
    state.controller._render()
    rows, values = renders[0]
    assert rows[0].shared != "Not enough compatible reference data"
    assert values["notice"] == message
    assert "24 session reports from 4 device enrollments" in values["details"]
    assert "does not measure EEG quality" in values["details"]
    assert "2026-10-08T15:00:00Z" in values["scope"]
    assert "Reports from this enrollment are excluded" in values["scope"]


class _LaunchDocument(DocumentRuntimeMixin, DocumentStimulusMixin, SimpleNamespace):
    pass


def _document_launch_methods(namespace):
    from fpvs_studio.core.trigger_codes import require_available_codes

    namespace.setdefault("ProjectFile", ProjectFile)
    namespace.setdefault("require_available_codes", require_available_codes)
    namespace.setdefault("nullcontext", nullcontext)
    namespace.setdefault("sys", SimpleNamespace(platform="win32"))
    repository = Path(__file__).resolve().parents[2]
    methods = []
    for relative, names in (
        ("src/fpvs_studio/gui/document_runtime.py", {"compile_session", "launch_compiled_session"}),
        ("src/fpvs_studio/gui/document.py", {
            "_replace_project", "_randomization_signature", "randomization_settings_signature",
        }),
    ):
        parsed = ast.parse((repository / relative).read_text(encoding="utf-8"))
        for node in ast.walk(parsed):
            if isinstance(node, ast.FunctionDef) and node.name in names:
                node.decorator_list = []
                methods.append(node)
    module = ast.Module(body=[
        ast.ImportFrom(module="__future__", names=[ast.alias(name="annotations")], level=0),
        *methods,
    ], type_ignores=[])
    exec(compile(ast.fix_missing_locations(module), "document_launch_guard", "exec"), namespace)
    return namespace


def _completed_handoff_config(project, project_root):
    source = (
        Path(__file__).resolve().parents[2] / "src/fpvs_studio/gui/document_runtime.py"
    )
    parsed = ast.parse(source.read_text(encoding="utf-8"))
    helper = next(node for node in parsed.body
                  if isinstance(node, ast.FunctionDef) and node.name == "_toolbox_handoff_config")
    module = ast.Module(body=[
        ast.ImportFrom(module="__future__", names=[ast.alias(name="annotations")], level=0),
        helper,
    ], type_ignores=[])
    namespace = {
        "export_project_config": export_project_config,
        "protocol_fingerprint": protocol_fingerprint,
        "load_settings": load_settings,
        "SharingStorageError": SharingStorageError,
        "DataSharingError": DataSharingError,
        "validate_library_scope": validate_library_scope,
        "ProjectRecordingSettings": ProjectRecordingSettings,
        "logging": logging,
    }
    exec(compile(ast.fix_missing_locations(module), str(source), "exec"), namespace)
    recording = project.settings.recording or ProjectRecordingSettings()
    return namespace["_toolbox_handoff_config"](
        project, project_root, None, recording.model_dump(mode="json"),
    )


@pytest.mark.parametrize("matching_enrollment", [False, True])
def test_completed_handoff_identity_survives_optout_without_using_stale_enrollment(
    sample_project, sample_project_root, matching_enrollment,
):
    fingerprint = protocol_fingerprint(sample_project, sample_project_root)
    profile = _profile().model_copy(update={
        "protocol_sha256": fingerprint if matching_enrollment else "b" * 64,
        "project_id": "7cfa432a-3a31-4b46-b699-510ca41f0594",
    })
    save_settings(sample_project_root, SharingSettings(profile=profile, enabled=False))
    toolbox = _completed_handoff_config(sample_project, sample_project_root)["toolbox"]
    assert toolbox["protocol_sha256"] == fingerprint
    assert not load_settings(sample_project_root).enabled
    if matching_enrollment:
        assert toolbox["experiment_id"] == profile.experiment_id
        assert toolbox["experiment_version"] == profile.experiment_version
        assert toolbox["study_id"] == profile.project_id
    else:
        assert toolbox["experiment_id"] == sample_project.meta.project_id
        assert toolbox["experiment_version"] is None
        assert toolbox["study_id"] is None


def test_completed_handoff_preserves_local_launch_with_malformed_sharing_settings(
    sample_project, sample_project_root, caplog,
):
    settings = sample_project_root / ".fpvs-data-sharing/settings.json"
    settings.parent.mkdir()
    settings.write_text("{invalid-json", encoding="utf-8")
    toolbox = _completed_handoff_config(sample_project, sample_project_root)["toolbox"]
    assert toolbox["protocol_sha256"] == protocol_fingerprint(sample_project, sample_project_root)
    assert toolbox["experiment_id"] == sample_project.meta.project_id
    assert toolbox["experiment_version"] is None
    assert toolbox["study_id"] is None
    assert settings.read_text(encoding="utf-8") == "{invalid-json"
    assert "toolbox_handoff_sharing_settings_invalid" in caplog.text


def test_completed_handoff_does_not_suppress_protocol_hash_failure(
    sample_project, sample_project_root, monkeypatch,
):
    def failed_hash(*_args):
        raise OSError("Synthetic asset read failure")

    monkeypatch.setitem(_completed_handoff_config.__globals__, "protocol_fingerprint", failed_hash)
    with pytest.raises(OSError, match="Synthetic asset read failure"):
        _completed_handoff_config(sample_project, sample_project_root)


@pytest.mark.parametrize("matching_scope", ["matching", "wrong_item", "wrong_version"])
def test_completed_handoff_requires_exact_library_scope_for_same_protocol_enrollment(
    sample_project, sample_project_root, caplog, matching_scope,
):
    origin = LibraryProjectOrigin(
        service_url="https://openfpvs.com", item_id="current-library-item",
        installed_version="2.0", local_project_id=sample_project.meta.project_id,
    )
    save_library_origin(sample_project_root, origin)
    profile = _profile().model_copy(update={
        "experiment_id": "other-item" if matching_scope == "wrong_item" else origin.item_id,
        "experiment_version": (
            "1.0" if matching_scope == "wrong_version" else origin.installed_version
        ),
        "protocol_sha256": protocol_fingerprint(sample_project, sample_project_root),
        "project_id": "7cfa432a-3a31-4b46-b699-510ca41f0594",
    })
    save_settings(sample_project_root, SharingSettings(profile=profile, enabled=False))
    toolbox = _completed_handoff_config(sample_project, sample_project_root)["toolbox"]
    assert toolbox["experiment_id"] == origin.item_id
    assert toolbox["experiment_version"] == origin.installed_version
    assert load_settings(sample_project_root).profile == profile
    assert not load_settings(sample_project_root).enabled
    if matching_scope == "matching":
        assert toolbox["study_id"] == profile.project_id
        assert "toolbox_handoff_enrollment_scope_mismatch" not in caplog.text
    else:
        assert toolbox["study_id"] is None
        assert "toolbox_handoff_enrollment_scope_mismatch" in caplog.text


@pytest.mark.parametrize("scenario", [
    "current", "edited_after_compilation", "current_setup_replacement", "versioned_frozen",
    "external_stimulus_replacement", "stale_replacement_source", "legacy_frozen",
    "legacy_frozen_external_change", "stale_frozen_style", "current_test", "frozen_test",
])
def test_launch_hash_and_layouts_belong_to_current_compiled_plan_only(
    sample_project, sample_project_root, scenario, monkeypatch,
):
    launches, hashed_projects = [], []
    from fpvs_studio.core import study_versions
    from fpvs_studio.core.participant_design import ParticipantStyle
    from fpvs_studio.core.serialization import save_project_file
    from fpvs_studio.core.study_versions import (
        current_version,
        ensure_working_setup,
        list_versions,
        prepare_setup_change,
    )
    from fpvs_studio.gui import participant_appearance
    from fpvs_studio.runtime.condition_recovery import build_replacement_session_plan

    local = scenario in {"current_test", "frozen_test"}
    sample_project.participant_style = ParticipantStyle(background="#113355")
    save_project_file(sample_project, sample_project_root / "project.json")

    def sharing_hash(project, root, verified_digest):
        hashed_projects.append(project)
        digest = protocol_fingerprint(project, root)
        assert verified_digest == (None if local else digest)
        return digest

    def appearance_factory(project, *, project_root, progress):
        assert project_root == sample_project_root
        assert callable(progress)
        return lambda: project

    monkeypatch.setattr(participant_appearance, "participant_engine_factory", appearance_factory)

    def launch(root, plan, **kwargs):
        launches.append((root, plan, kwargs["launch_settings"], kwargs["engine_factory"]()))
        return SimpleNamespace()

    namespace = _document_launch_methods({
        "cast": cast, "CompileError": CompileError, "ValidationError": ValidationError,
        "compile_session_plan": compile_session_plan, "EngineName": EngineName,
        "DocumentError": RuntimeError, "LaunchSummary": object,
        "LaunchSettings": lambda **values: SimpleNamespace(**values),
        "_sharing_protocol": sharing_hash, "_document_dependency": lambda _name: launch,
        "_toolbox_handoff_config": lambda *_args: {"synthetic": True},
        "category_conflict_condition_ids": lambda _project: (),
        "supports_independent_randomization": supports_independent_randomization,
        "needs_detection_draw": needs_detection_draw,
    })
    document = _LaunchDocument(
        _project=sample_project, _project_root=sample_project_root, _last_session_plan=None,
        experiment_test_mode_enabled=local, local_testing_enabled=local, companion_required=False,
        recording_configuration={"recording_backend": "serial"},
        uses_default_recording_configuration=sample_project.settings.recording is None,
        attentional_blink_pilot_mode_enabled=False, _session_export_mode="full",
        validate_recording_launch=lambda: None, refresh_participant_summary_if_stale=lambda: None,
        ensure_unused_session_seed_for_launch=lambda: None,
        prepare_protocol_change=lambda project, **kw: prepare_setup_change(
            sample_project_root, project, **kw
        ),
        validation_report=lambda **_values: SimpleNamespace(is_valid=True),
        session_plan_changed=_Signal(), project_changed=_Signal(), _set_dirty=lambda _value: None,
        _randomization_signature=namespace["_randomization_signature"],
        randomization_settings_signature=lambda: namespace["randomization_settings_signature"](
            document,
        ),
    )
    plan = namespace["compile_session"](
        document, refresh_hz=60.0, condition_ids=["faces"] if local else None,
    )
    monkeypatch.setattr(study_versions, "_assets",
                        lambda *args: pytest.fail("Research launch archived stimuli"))
    ensure_working_setup(sample_project_root)
    version = current_version(sample_project_root)
    options = {}
    if scenario in {"edited_after_compilation", "stale_replacement_source"}:
        changed = sample_project.model_copy(update={"conditions": [
            condition.model_copy(update={"instructions": "Different reviewed instructions."})
            for condition in sample_project.conditions
        ]})
        namespace["_replace_project"](document, changed)
        assert document._last_session_plan is None
    if scenario == "stale_frozen_style":
        # A style-only revision has the same sharing hash but a different study version.
        changed = sample_project.model_copy(update={"participant_style": None})
        study_versions.commit_setup_change(
            sample_project_root, changed, prepare_setup_change(sample_project_root, changed),
            "Reset appearance", lambda _: {}, save_version=False, completed_setup=False,
        )
        namespace["_replace_project"](document, changed)
        assert protocol_fingerprint(changed, sample_project_root) == protocol_fingerprint(
            sample_project, sample_project_root,
        )
    if scenario not in {"current", "current_test", "edited_after_compilation"}:
        source = plan
        plan = build_replacement_session_plan(source, source.ordered_entries()[0].condition_id)
        if scenario in {"current_setup_replacement", "stale_replacement_source"}:
            options["replacement_source"] = source
        else:
            options["frozen_record"] = SimpleNamespace(
                protocol_version_id=None if scenario.startswith("legacy") else version.version_id
            )
    if scenario in {"external_stimulus_replacement", "legacy_frozen_external_change"}:
        # This legacy project has no manifest or checkpoint. The already verified
        # research launch still protects its image bytes on the next attempt.
        namespace["launch_compiled_session"](
            document, source, participant_number="1", display_index=None,
        )
        launches.clear()
        asset = next((sample_project_root / "stimuli").rglob("*.png"))
        asset.write_bytes(asset.read_bytes() + b"changed")
    if scenario in {
        "external_stimulus_replacement", "legacy_frozen_external_change",
        "stale_replacement_source", "stale_frozen_style",
    }:
        with pytest.raises(RuntimeError, match="changed"):
            namespace["launch_compiled_session"](
                document, plan, participant_number="1", display_index=None, **options
            )
        assert not launches
        assert not list_versions(sample_project_root)
        return
    namespace["launch_compiled_session"](
        document, plan, participant_number="1", display_index=None, **options,
    )
    assert len(launches) == 1 and launches[0][1] is plan  # Local launch still proceeds.
    assert not list_versions(sample_project_root)
    supplied = launches[0][2].sharing_protocol_sha256
    if scenario in {"edited_after_compilation", "legacy_frozen", "frozen_test"}:
        assert launches[0][3] is None
        assert supplied is None
        assert hashed_projects == []
        assert launches[0][2].studio_protocol_version_id is None
    else:
        assert launches[0][3] is sample_project
        assert supplied == protocol_fingerprint(sample_project, sample_project_root)
        assert hashed_projects == [sample_project]
        assert launches[0][2].studio_protocol_version_id == (None if local else version.version_id)
        assert launches[0][2].toolbox_handoff_config


@pytest.mark.parametrize("edit", ["replace", "add", "remove"])
def test_external_image_change_since_checkpoint_can_be_reviewed_and_saved_without_a_new_version(
    sample_project, sample_project_root, monkeypatch, edit,
):
    from fpvs_studio.core import study_versions
    from fpvs_studio.core.data_sharing import protocol_fingerprint_with_assets
    from fpvs_studio.core.run_stimulus_identity import verify_run_stimuli
    from fpvs_studio.core.serialization import save_project_file

    root = sample_project_root
    save_project_file(sample_project, root / "project.json")
    def lookup(_root):
        return {}

    study_versions.commit_setup_change(
        root, sample_project, study_versions.prepare_setup_change(root, sample_project), "", lookup,
        save_version=True,
    )
    initial = study_versions.current_version(root).version_id
    _, original = protocol_fingerprint_with_assets(sample_project, root)
    monkeypatch.setattr(study_versions, "_assets", lambda *_: pytest.fail("Archived a stimulus"))
    relative = next(iter(original))
    path = root / relative
    prior = path.read_bytes()
    if edit == "add":
        path = path.with_name("new.png")
        relative = path.relative_to(root).as_posix()

    def change():
        if edit == "remove":
            path.unlink()
        else:
            path.write_bytes(prior + b"replacement")

    change()
    _, replaced = protocol_fingerprint_with_assets(sample_project, root)
    with pytest.raises(ValueError, match="stimulus files changed"):
        verify_run_stimuli(root, initial, replaced)
    draft = study_versions.prepare_setup_change(root, sample_project)
    assert dict(draft.observed_changes) == {relative: replaced.get(relative)}

    if edit == "add":
        path.unlink()
    else:
        path.write_bytes(prior)
    _, restored = protocol_fingerprint_with_assets(sample_project, root)
    verify_run_stimuli(root, initial, restored)
    assert not study_versions.prepare_setup_change(root, sample_project).changes

    change()
    with pytest.raises(ValueError, match="stimulus files changed"):
        verify_run_stimuli(root, initial, replaced)
    draft = study_versions.prepare_setup_change(root, sample_project)
    study_versions.commit_setup_change(root, sample_project, draft, "", lookup, save_version=False)
    accepted = study_versions.current_version(root).version_id
    assert accepted != initial
    assert [v.version_id for v in study_versions.list_versions(root)] == [initial]
    verify_run_stimuli(root, accepted, replaced)


def test_sharing_privacy_tooltips_describe_current_fields_without_importing_qt():
    source = Path(__file__).resolve().parents[2] / "src/fpvs_studio/gui/data_sharing_dialog.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    tooltips = {}
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == "setToolTip" and isinstance(node.func.value, ast.Attribute)
            and node.args and isinstance(node.args[0], ast.Constant)
        ):
            tooltips[node.func.value.attr] = node.args[0].value
    privacy = " ".join(tooltips["enabled_checkbox"].split())
    for field in (
        "age", "sex", "handedness", "colorblind status", "reviewed electrode removals",
        "coded study and session IDs", "protocol fingerprint", "random report ID",
        "completion time", "condition IDs and order", "observation count", "scoring method",
        "refresh rate and response window", "holds unsent reports", "Retry pending",
    ):
        assert field in privacy
    assert "No original participant numbers" in privacy
    assert "names, notes, raw EEG or individual answers" in privacy
    assert "Comparisons cover fixation only" in privacy
    assert "unless you opted out" in tooltips["connect_button"]
    assert "won’t upload past sessions" in tooltips["connect_button"]
