"""GUI-facing document adapter over editable project and backend services. It mediates
ProjectFile editing, preprocessing, compilation, preflight preparation, and launch
requests so widgets do not duplicate domain logic. This module owns authoring-session
coordination, not widget layout and not runtime playback or engine implementation."""

from __future__ import annotations

import random
from collections.abc import Callable, Mapping
from concurrent.futures import Future
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QThread, Signal, Slot

from fpvs_studio.core.condition_timing import cycle_based_project, propose_condition_timing
from fpvs_studio.core.demographics import DemographicsQuestion
from fpvs_studio.core.enums import ExperimentCategory
from fpvs_studio.core.experiment_categories import category_conflict_condition_ids
from fpvs_studio.core.masking import condition_masking
from fpvs_studio.core.models import (
    ConditionTemplateProfile,
    ProjectFile,
    ProjectPresentationSettings,
    ProjectRecordingSettings,
    ProjectValidationReport,
    normalize_manual_removed_electrodes,
    utc_now,
)
from fpvs_studio.core.paths import (
    filesystem_path,
    project_json_path,
    stimulus_manifest_path,
)
from fpvs_studio.core.project_bundle import export_project_bundle
from fpvs_studio.core.project_config import (
    ProjectConfigError,
    export_project_config,
    find_latest_completed_session_dir,
    find_latest_completed_toolbox_config,
    write_project_config,
)
from fpvs_studio.core.project_service import (
    create_project,
    rename_project,
    save_project_recording_settings,
)
from fpvs_studio.core.randomization import (
    RandomizationSeeds,
    configured_randomization_seeds,
    effective_randomization_mode,
    generate_randomization_seeds,
    needs_detection_draw,
    participant_randomization_seeds,
    supports_independent_randomization,
)
from fpvs_studio.core.serialization import load_project_file, save_project_file
from fpvs_studio.core.session_plan import SessionPlan
from fpvs_studio.core.setup_lock import (
    SetupEditAuthorization,
    read_setup_lock,
)
from fpvs_studio.core.special_conditions import DetectionMarkerCodes
from fpvs_studio.core.study_lifecycle import database_path, read_study
from fpvs_studio.core.study_versions import (
    ProtocolDraft,
    commit_setup_change,
    prepare_setup_change,
)
from fpvs_studio.core.trigger_codes import (
    LOCKED_ODDBALL_TRIGGER_CODE,
    assigned_event_marker_codes,
    event_marker_assignment_error,
    require_available_codes,
    supports_every_image_markers,
)
from fpvs_studio.core.validation import validate_condition_repeat_cycle_consistency
from fpvs_studio.engines.registry import create_engine
from fpvs_studio.gui.companion_gate import CompanionGate
from fpvs_studio.gui.document_conditions import DocumentConditionMixin
from fpvs_studio.gui.document_runtime import DocumentRuntimeMixin
from fpvs_studio.gui.document_stimuli import DocumentStimulusMixin
from fpvs_studio.gui.document_support import (
    _CONDITION_LENGTH_ERROR_MESSAGE,
    _CONDITION_REPEAT_CYCLE_MISMATCH_PREFIX,
    ConditionStimulusRow,
    DocumentError,
    LaunchSummary,
    default_fixation_settings,
    default_session_settings,
    default_trigger_settings,
    resolve_project_location,
)
from fpvs_studio.gui.document_support import (
    format_validation_report as _format_validation_report,
)
from fpvs_studio.gui.document_support import (
    validated_copy as _validated_copy,
)
from fpvs_studio.preprocessing.manifest import read_stimulus_manifest
from fpvs_studio.preprocessing.models import StimulusManifest
from fpvs_studio.preprocessing.normalization import ImageNormalizationScan
from fpvs_studio.recording_companion import recorder_family
from fpvs_studio.runtime.export_modes import EXPORT_MODE_FULL, VALID_EXPORT_MODES
from fpvs_studio.runtime.launcher import launch_session
from fpvs_studio.runtime.participant_history import (
    completed_session_seeds,
    generate_unused_session_seed,
)
from fpvs_studio.runtime.participant_workbooks import (
    refresh_participant_summary_if_stale,
    write_group_summary,
)
from fpvs_studio.runtime.preflight import preflight_session_plan

_SESSION_SEED_UPPER_BOUND = 2**31

__all__ = [
    "ConditionStimulusRow",
    "DocumentError",
    "LaunchSummary",
    "ProjectDocument",
    "ProjectConfigError",
    "_CONDITION_LENGTH_ERROR_MESSAGE",
    "_CONDITION_REPEAT_CYCLE_MISMATCH_PREFIX",
    "create_engine",
    "default_fixation_settings",
    "default_session_settings",
    "default_trigger_settings",
    "launch_session",
    "preflight_session_plan",
    "refresh_participant_summary_if_stale",
    "resolve_project_location",
]


def _recording_configuration_parts(
    configuration: dict[str, object],
) -> tuple[ProjectRecordingSettings, str | None]:
    """Separate a project BioSemi port edit from the typed recording-device draft."""

    fields = dict(configuration)
    serial_port = fields.pop("serial_port", None)
    recording = ProjectRecordingSettings.model_validate(fields)
    if "serial_port" in configuration:
        if not isinstance(serial_port, str) or not serial_port.strip():
            raise ValueError("BioSemi serial port must be nonblank text.")
        if recording.recording_backend not in ("serial", "biosemi_active_three"):
            raise ValueError("Only a BioSemi recording device can change its serial port.")
        return recording, serial_port.strip()
    return recording, None


class ProjectDocument(
    QObject,
    DocumentConditionMixin,
    DocumentStimulusMixin,
    DocumentRuntimeMixin,
):
    """Live project document used by the Phase 5 authoring GUI."""

    project_changed = Signal()
    dirty_changed = Signal(bool)
    manifest_changed = Signal()
    session_plan_changed = Signal()
    image_preparation_progress = Signal(int, int, object)
    randomization_changed = Signal()
    saved = Signal()
    _display_resolution_save_requested = Signal(int, int, object)

    def __init__(
        self,
        *,
        project_root: Path,
        project: ProjectFile,
        manifest: StimulusManifest | None = None,
    ) -> None:
        super().__init__()
        self.companion = CompanionGate(self)
        self._project_root = Path(project_root)
        self._automatic_session_seed: int | None = None
        self.setup_save_handler: Callable[[ProjectFile, bool], None] | None = None
        self.setup_edit_authorization: SetupEditAuthorization | None = None
        self._display_resolution_save_requested.connect(
            self._save_display_resolution_for_launch, Qt.ConnectionType.BlockingQueuedConnection,
        )
        self._project = cycle_based_project(project)
        self.project_changed.connect(self.companion.sync)
        # Edits are staged on the live model. Keep the actual opened revision
        # separate so a new review cannot silently adopt another editor's save.
        self._saved_project = (
            project.model_copy(deep=True) if self.project_file_path.is_file() else None
        )
        self._manifest = manifest
        self._dirty = False
        self._session_export_mode = EXPORT_MODE_FULL
        self._default_recording_configuration = ProjectRecordingSettings()
        self._require_biosemi_recording_confirmation = True
        self._show_sophia_mode_ticker = False
        self._experiment_test_mode_enabled = False
        self.show_test_demographics = False
        self.save_test_demographics_preference: Callable[[bool], None] | None = None
        self._attentional_blink_pilot_mode_enabled = False
        self._last_session_plan: SessionPlan | None = None
        self._pending_randomization: (
            tuple[tuple[str, int | None], tuple[object, ...], RandomizationSeeds] | None
        ) = None
        self._last_resolved_randomization: RandomizationSeeds | None = None
        self._image_normalization_scan_cache: (
            tuple[
                tuple[object, ...],
                ImageNormalizationScan,
            ]
            | None
        ) = None

    @classmethod
    def create_new(
        cls,
        *,
        parent_dir: Path,
        project_name: str,
        condition_template_profile: ConditionTemplateProfile | None = None,
        experiment_category: ExperimentCategory = ExperimentCategory.FPVS_ODDBALL,
        randomized_blocks: bool = False,
        display_overrides: dict[str, object] | None = None,
    ) -> ProjectDocument:
        """Scaffold a new project and open it as a live document."""

        scaffold = create_project(
            parent_dir,
            project_name,
            condition_template_profile=condition_template_profile,
            experiment_category=experiment_category,
            display_overrides=display_overrides,
        )
        manifest = read_stimulus_manifest(scaffold.project_root)
        document = cls(
            project_root=scaffold.project_root,
            project=scaffold.project,
            manifest=manifest,
        )
        if randomized_blocks and supports_independent_randomization(document.project):
            document.update_session_settings(condition_ordering="randomized_blocks")
            document.save()
        return document

    @classmethod
    def open_existing(cls, project_location: Path) -> ProjectDocument:
        """Load an existing project directory or `project.json` file."""

        project_root, project, manifest = cls.read_existing(project_location)
        return cls(project_root=project_root, project=project, manifest=manifest)

    @staticmethod
    def read_existing(
        project_location: Path,
    ) -> tuple[Path, ProjectFile, StimulusManifest | None]:
        """Read project data on a worker without constructing a GUI-thread document."""

        project_file_path = resolve_project_location(project_location)
        project = load_project_file(project_file_path)
        project_root = project_file_path.parent
        manifest_path = stimulus_manifest_path(project_root)
        manifest = (
            read_stimulus_manifest(project_root)
            if filesystem_path(manifest_path).is_file() else None
        )
        return project_root, project, manifest

    @property
    def project(self) -> ProjectFile:
        """Return the live editable project model."""

        return self._project

    @property
    def project_root(self) -> Path:
        """Return the current project root path."""

        return self._project_root

    def study_lineage(self) -> str | None:
        state = read_study(self.project_root)
        return state.created_from if state else None

    @property
    def project_file_path(self) -> Path:
        """Return the canonical `project.json` path for the live document."""

        return project_json_path(self._project_root)

    @property
    def manifest(self) -> StimulusManifest | None:
        """Return the current preprocessing manifest when available."""

        return self._manifest

    @property
    def dirty(self) -> bool:
        """Return whether the document has unsaved changes."""

        return self._dirty

    @property
    def session_export_mode(self) -> str:
        """Return the runtime export mode used for launches from this document."""

        return self._session_export_mode

    @property
    def companion_family(self) -> str | None:
        return recorder_family(self.recording_configuration.get("recording_backend"))

    @property
    def companion_required(self) -> bool:
        return (
            self.companion.settings[0] and not self.local_testing_enabled
            and self.companion_family is not None
        )

    def companion_launch_notice(self, blocker: str) -> str:
        if blocker and self.companion_family == "biosemi" and not self.companion.playing:
            status = (
                f"Studio needs to verify recording on the recording PC before launch.\n{blocker}"
            )
        else:
            status = blocker or f"Recording: {self.companion.result[1]}"
        return "\n".join(filter(None, (status, self.companion.version_notice)))

    def companion_blocker(self) -> str:
        return self.companion.blocker() if self.companion_required else ""

    @property
    def require_biosemi_recording_confirmation(self) -> bool:
        """Return whether GUI launches require the BioSemi recording safety check."""

        return (
            self._require_biosemi_recording_confirmation
            and not self.local_testing_enabled
            and self.recording_configuration.get("recording_backend") in (
                "serial", "biosemi_active_three",
            )
        )

    @property
    def show_sophia_mode_ticker(self) -> bool:
        """Return whether Home should show the recording reminder ticker."""

        return self._show_sophia_mode_ticker

    @property
    def experiment_test_mode_enabled(self) -> bool:
        """Return whether launches use the explicit no-hardware verification mode."""

        return self._experiment_test_mode_enabled and not self.attentional_blink_pilot_mode_enabled

    @property
    def attentional_blink_pilot_mode_enabled(self) -> bool:
        """Apply the app pilot preference only to attentional-blink experiments."""

        return (
            self._attentional_blink_pilot_mode_enabled
            and self._project.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK
        )

    @property
    def local_testing_enabled(self) -> bool:
        """Return whether this launch explicitly skips local hardware checks."""

        return self.experiment_test_mode_enabled or self.attentional_blink_pilot_mode_enabled

    @property
    def last_session_plan(self) -> SessionPlan | None:
        """Return the most recently compiled session plan."""

        return self._last_session_plan

    def update_project_name(self, name: str) -> None:
        """Update the project display name."""

        meta = _validated_copy(self._project.meta, name=name)
        self._apply_project_update(meta=meta)

    def rename_saved_project(self, name: str) -> None:
        """Save only the name and keep unrelated in-memory edits unsaved."""
        saved_meta = rename_project(self.project_root, name, expected_project=self._saved_project)
        if self._saved_project is not None:
            self._saved_project.meta = saved_meta
        was_dirty = self.dirty
        meta = _validated_copy(
            self._project.meta, name=saved_meta.name, updated_at=saved_meta.updated_at,
        )
        self._apply_project_update(meta=meta)
        self._set_dirty(was_dirty)

    def update_project_description(self, description: str) -> None:
        """Update the optional project description."""

        meta = _validated_copy(self._project.meta, description=description)
        self._apply_project_update(meta=meta)

    def update_demographics_questions(self, questions: list[DemographicsQuestion]) -> None:
        """Set the project questionnaire in participant presentation order."""

        if questions != self._project.demographics_questions:
            self._apply_project_update(demographics_questions=questions)

    def update_allow_repeated_participant_sessions(self, enabled: bool) -> None:
        """Set whether an existing participant may start another numbered session."""

        settings = _validated_copy(
            self._project.settings, allow_repeated_participant_sessions=enabled,
        )
        self._apply_project_update(settings=settings)

    def update_manual_removed_electrodes(
        self,
        participant_number: str,
        electrodes: str | list[str] | tuple[str, ...],
    ) -> None:
        """Update the participant-specific manually removed electrode list."""

        participant_number = participant_number.strip()
        if not participant_number or not participant_number.isdigit():
            raise DocumentError("Participant number must contain digits only.")
        entries = {
            key: list(value) for key, value in self._project.manual_removed_electrodes.items()
        }
        entries[participant_number] = normalize_manual_removed_electrodes(electrodes)
        self._apply_project_update(manual_removed_electrodes=entries)

    def update_display_settings(self, **updates: object) -> None:
        """Update project display settings through Pydantic validation."""

        display = _validated_copy(self._project.settings.display, **updates)
        presentation = self._project.settings.presentation
        if "stimulus_width_degrees" in updates:
            geometry = presentation.defaults.image_geometry
            if geometry.width_degrees is not None:
                defaults = _validated_copy(
                    presentation.defaults,
                    image_geometry=_validated_copy(
                        geometry,
                        width_degrees=display.stimulus_width_degrees,
                    ),
                )
                presentation = _validated_copy(presentation, defaults=defaults)
        settings = _validated_copy(
            self._project.settings,
            display=display,
            presentation=presentation,
        )
        updated = _validated_copy(self._project, settings=settings)
        self._replace_project(cycle_based_project(updated))

    def save_display_resolution(self, width_px: int, height_px: int) -> None:
        """Persist explicit pixel dimensions before adopting them in the document."""
        if self.setup_save_handler is not None and QThread.currentThread() != self.thread():
            # The launch worker must wait for the author's version decision. The live
            # document owns that UI and dispatches its file operations to workers.
            result: Future[None] = Future()
            self._display_resolution_save_requested.emit(width_px, height_px, result)
            if not result.done():
                raise DocumentError("Display resolution review closed.")
            result.result()
            return
        self._persist_display_resolution(width_px, height_px)

    @Slot(int, int, object)
    def _save_display_resolution_for_launch(
        self, width_px: int, height_px: int, result: Future[None],
    ) -> None:
        try:
            self._persist_display_resolution(width_px, height_px)
        except Exception as error:
            result.set_exception(error)
        else:
            result.set_result(None)

    def _persist_display_resolution(self, width_px: int, height_px: int) -> None:
        display = _validated_copy(
            self._project.settings.display,
            screen_width_px=width_px,
            screen_height_px=height_px,
            use_current_screen_resolution=False,
        )
        settings = _validated_copy(self._project.settings, display=display)
        self._persist_project_update(_validated_copy(self._project, settings=settings))

    def update_protocol_settings(self, **updates: object) -> None:
        """Update project-wide FPVS timing through Pydantic validation."""

        protocol = _validated_copy(self._project.settings.protocol, **updates)
        settings = _validated_copy(self._project.settings, protocol=protocol)
        project = _validated_copy(self._project, settings=settings)
        if protocol != self._project.settings.protocol:
            durations = {
                condition.condition_id: condition.stream_duration_seconds
                for condition in project.conditions
                if condition.stream_duration_seconds is not None
            }
            if durations:
                try:
                    project = propose_condition_timing(
                        project, durations=durations,
                        refresh_hz=project.settings.display.preferred_refresh_hz,
                    )
                except ValueError as error:
                    raise DocumentError(str(error)) from error
        self._replace_project(project)

    def update_session_settings(self, **updates: object) -> None:
        """Update session settings through Pydantic validation."""

        session = _validated_copy(self._project.settings.session, **updates)
        settings = _validated_copy(self._project.settings, session=session)
        self._apply_project_update(settings=settings)

    def update_presentation_settings(self, **updates: object) -> None:
        """Update project-wide presentation defaults through Pydantic validation."""

        presentation = _validated_copy(self._project.settings.presentation, **updates)
        settings = _validated_copy(self._project.settings, presentation=presentation)
        self._apply_project_update(settings=settings)

    def set_project_presentation(self, presentation: ProjectPresentationSettings) -> None:
        """Replace the complete project presentation settings atomically."""

        display = self._project.settings.display
        geometry = presentation.defaults.image_geometry
        if geometry.width_degrees is not None:
            display = _validated_copy(
                display,
                stimulus_width_degrees=geometry.width_degrees,
            )
        settings = _validated_copy(
            self._project.settings,
            presentation=presentation,
            display=display,
        )
        self._apply_project_update(settings=settings)

    def update_condition_defaults(self, **updates: object) -> None:
        """Update project-wide condition defaults through Pydantic validation."""

        condition_defaults = _validated_copy(self._project.settings.condition_defaults, **updates)
        settings = _validated_copy(self._project.settings, condition_defaults=condition_defaults)
        self._apply_project_update(settings=settings)

    def generate_new_session_seed(self) -> int:
        """Generate and persist a fresh stored random order seed."""

        if self.uses_independent_randomization:
            return self.generate_new_randomization_seeds().condition_order_seed
        seed = self._generate_unused_session_seed()
        self.update_session_settings(session_seed=seed)
        return seed

    def randomize_session_seed_for_app_launch(self) -> int:
        """Generate a fresh random order seed for the current app launch without marking dirty."""

        seed = self.generate_session_seed_for_app_launch()
        self.apply_session_seed_for_app_launch(seed)
        return seed

    def generate_session_seed_for_app_launch(self) -> int:
        """Generate a fresh random order seed without mutating the live document."""

        if self.uses_independent_randomization:
            return configured_randomization_seeds(self._project).condition_order_seed
        return self._generate_unused_session_seed()

    def apply_session_seed_for_app_launch(
        self, seed: int, *, expected_signature: tuple[object, ...] | None = None,
    ) -> bool:
        """Apply only a current legacy app-open result without changing authored seeds."""

        if self.uses_independent_randomization or (
            expected_signature is not None
            and expected_signature != self.randomization_settings_signature()
        ):
            return False
        self._replace_session_seed_without_dirty(seed)
        return True

    def ensure_unused_session_seed_for_launch(self) -> int:
        """Refresh Masking attempts; other studies retain unused preview seeds."""

        if self.uses_independent_randomization:
            return configured_randomization_seeds(self._project).condition_order_seed
        seed = self._project.settings.session.session_seed
        masking = any(condition_masking(self._project, condition) is not None
                      for condition in self._project.conditions)
        if masking or seed in completed_session_seeds(self._project_root):
            seed = self._generate_unused_session_seed()
            self._replace_session_seed_without_dirty(seed)
        return seed

    @property
    def uses_independent_randomization(self) -> bool:
        """Whether this project uses the ordinary FPVS three-seed contract."""

        return supports_independent_randomization(self._project)

    @staticmethod
    def _randomization_signature(project: ProjectFile) -> tuple[object, ...]:
        session = project.settings.session
        return (supports_independent_randomization(project), session.randomization_mode,
                session.randomization_modes, needs_detection_draw(project),
                session.session_seed, session.stimulus_seed, session.fixation_seed,
                tuple(session.saved_condition_order) if session.saved_condition_order is not None
                else None)

    def randomization_settings_signature(self) -> tuple[object, ...]:
        """Identify settings whose edits must invalidate pending/generated launch seeds."""

        return self._randomization_signature(self._project)

    def update_randomization_settings(
        self, *, mode: str | None = None, stimulus_seed: int | None = None,
        condition_order_seed: int | None = None, fixation_seed: int | None = None,
        modes: dict[str, str] | None = None,
    ) -> None:
        """Initialize the legacy bridge and atomically edit the three configured seeds."""

        if not self.uses_independent_randomization:
            raise DocumentError("Independent seeds are available for ordinary FPVS conditions.")
        configured = (
            RandomizationSeeds(
                condition_order_seed=condition_order_seed, stimulus_seed=stimulus_seed,
                fixation_seed=fixation_seed,
            )
            if (condition_order_seed is not None and stimulus_seed is not None
                and fixation_seed is not None)
            else configured_randomization_seeds(self._project)
        )
        from fpvs_studio.core.models import RandomizationModes

        choices = (RandomizationModes.model_validate(modes) if modes is not None else
                   None if mode is not None else self._project.settings.session.randomization_modes)
        self.update_session_settings(
            randomization_mode=(choices.aggregate if choices is not None else
                                mode if mode is not None else
                                effective_randomization_mode(self._project)),
            randomization_modes=choices,
            session_seed=(configured.condition_order_seed if condition_order_seed is None
                          else condition_order_seed),
            stimulus_seed=configured.stimulus_seed if stimulus_seed is None else stimulus_seed,
            fixation_seed=configured.fixation_seed if fixation_seed is None else fixation_seed,
        )

    def generate_new_randomization_seeds(self, *, mode: str | None = None) -> RandomizationSeeds:
        """Explicitly replace the configured triplet using the core generation owner."""

        seeds = generate_randomization_seeds()
        self.update_randomization_settings(
            mode=mode, stimulus_seed=seeds.stimulus_seed,
            condition_order_seed=seeds.condition_order_seed, fixation_seed=seeds.fixation_seed,
        )
        return seeds

    def prepare_participant_randomization(
        self, participant_number: str, participant_session_number: int | None,
    ) -> RandomizationSeeds | None:
        """Resolve once per pending participant launch and retain the triplet for retries."""

        if not self.uses_independent_randomization:
            return None
        key = (participant_number, participant_session_number)
        signature = self.randomization_settings_signature()
        if self._pending_randomization is not None:
            pending_key, pending_signature, seeds = self._pending_randomization
            if key == pending_key and signature == pending_signature:
                return seeds
        seeds = (
            configured_randomization_seeds(self._project)
            if effective_randomization_mode(self._project) == "fixed"
            and not needs_detection_draw(self._project) else
            participant_randomization_seeds(self._project, generate_randomization_seeds())
        )
        self._pending_randomization = (key, signature, seeds)
        self.randomization_changed.emit()
        return seeds

    def finish_participant_randomization(
        self, *, participant_number: str | None = None,
        resolved_seeds: RandomizationSeeds | None = None,
    ) -> None:
        """Finish a launched visit; a later participant session resolves independently."""

        if self._pending_randomization is not None:
            key, _signature, pending_seeds = self._pending_randomization
            if ((participant_number is not None and participant_number != key[0])
                    or (resolved_seeds is not None and resolved_seeds != pending_seeds)):
                return
            self._last_resolved_randomization = self._pending_randomization[2]
            self._pending_randomization = None
            self.randomization_changed.emit()

    def resolved_randomization_status(self) -> tuple[RandomizationSeeds | None, str]:
        """Keep configured fields distinct from a pending or last launch resolution."""

        if self._pending_randomization is not None:
            return self._pending_randomization[2], "Pending launch"
        return self._last_resolved_randomization, "Last launch"

    def set_session_export_mode(self, export_mode: str) -> None:
        """Set the app-level run export mode used for future launches."""

        if export_mode not in VALID_EXPORT_MODES:
            valid_values = "', '".join(sorted(VALID_EXPORT_MODES))
            raise DocumentError(f"Run export mode must be one of '{valid_values}'.")
        self._session_export_mode = export_mode

    def set_recording_configuration(self, configuration: dict[str, object]) -> None:
        """Edit the project's device choice through the normal document save flow."""

        recording, serial_port = _recording_configuration_parts(configuration)
        triggers = self._project.settings.triggers
        if serial_port is not None:
            triggers = _validated_copy(triggers, serial_port=serial_port)
        settings = _validated_copy(self._project.settings, recording=recording, triggers=triggers)
        self._apply_project_update(settings=settings)

    @property
    def recording_configuration(self) -> dict[str, object]:
        """Resolve this project's override or the injected computer default."""

        recording = self._project.settings.recording or self._default_recording_configuration
        return recording.model_dump(mode="json")

    @property
    def uses_default_recording_configuration(self) -> bool:
        """Return whether this project inherits the computer's recording choice."""

        return self._project.settings.recording is None

    def set_default_recording_configuration(self, configuration: dict[str, object]) -> None:
        """Update the injected computer preference without editing project state."""

        recording = ProjectRecordingSettings.model_validate(configuration)
        if self._default_recording_configuration == recording:
            return
        self._default_recording_configuration = recording
        if self.uses_default_recording_configuration:
            self.project_changed.emit()

    def save_recording_configuration(self, configuration: dict[str, object]) -> None:
        """Apply only recording settings on disk and retain unrelated unsaved edits."""

        recording, serial_port = _recording_configuration_parts(configuration)
        triggers = self._project.settings.triggers
        if serial_port is not None:
            triggers = _validated_copy(triggers, serial_port=serial_port)
        settings = _validated_copy(self._project.settings, recording=recording, triggers=triggers)
        project = _validated_copy(self._project, settings=settings)
        save_project_recording_settings(self.project_root, recording, serial_port=serial_port,
                                        reviewed_save=self._save_protocol)
        self._project = project
        self.project_changed.emit()

    def use_default_recording_configuration(self) -> None:
        """Save inheritance while retaining unrelated saved data and open drafts."""

        if self.uses_default_recording_configuration:
            return
        save_project_recording_settings(self.project_root, None, reviewed_save=self._save_protocol)
        settings = _validated_copy(self._project.settings, recording=None)
        self._project = _validated_copy(self._project, settings=settings)
        self.project_changed.emit()

    def set_require_biosemi_recording_confirmation(self, required: bool) -> None:
        """Set whether GUI launches require the BioSemi recording safety check."""

        required = bool(required)
        if self._require_biosemi_recording_confirmation == required:
            return
        self._require_biosemi_recording_confirmation = required
        self.project_changed.emit()

    def set_show_sophia_mode_ticker(self, enabled: bool) -> None:
        """Set whether Home shows the ticker when the recording reminder is enabled."""

        enabled = bool(enabled)
        if self._show_sophia_mode_ticker == enabled:
            return
        self._show_sophia_mode_ticker = enabled
        self.project_changed.emit()

    def set_experiment_test_mode_enabled(self, enabled: bool) -> None:
        """Set the app-level experiment verification launch preference."""

        enabled = bool(enabled)
        if self._experiment_test_mode_enabled == enabled:
            return
        self._experiment_test_mode_enabled = enabled
        self.project_changed.emit()

    def set_attentional_blink_pilot_mode_enabled(self, enabled: bool) -> None:
        """Set the app-only pilot preference without editing the project."""

        enabled = bool(enabled)
        if self._attentional_blink_pilot_mode_enabled == enabled:
            return
        self._attentional_blink_pilot_mode_enabled = enabled
        self.project_changed.emit()

    def _generate_unused_session_seed(self) -> int:
        try:
            return generate_unused_session_seed(
                self._project_root,
                rng=random.SystemRandom(),
                upper_bound=_SESSION_SEED_UPPER_BOUND,
            )
        except RuntimeError as exc:
            raise DocumentError(str(exc)) from exc

    def _replace_session_seed_without_dirty(self, seed: int) -> None:
        self._automatic_session_seed = seed
        session = _validated_copy(self._project.settings.session, session_seed=seed)
        settings = _validated_copy(self._project.settings, session=session)
        self._project = _validated_copy(self._project, settings=settings)
        self._last_session_plan = None

    def update_fixation_settings(self, **updates: object) -> None:
        """Update fixation settings through Pydantic validation."""

        fixation = _validated_copy(self._project.settings.fixation_task, **updates)
        settings = _validated_copy(self._project.settings, fixation_task=fixation)
        self._apply_project_update(settings=settings)

    def update_trigger_settings(self, **updates: object) -> None:
        """Update trigger settings through Pydantic validation."""

        triggers = _validated_copy(self._project.settings.triggers, **updates)
        settings = _validated_copy(self._project.settings, triggers=triggers)
        self._apply_project_update(settings=settings)

    def set_event_markers(
        self,
        marker_mode: str,
        oddball_code: int,
        condition_codes: Mapping[str, tuple[int, int | None]],
        *,
        fixation_lead_in_code: int | None = None,
        detection_codes: Mapping[str, DetectionMarkerCodes | None] | None = None,
    ) -> None:
        """Stage a complete marker-map edit through the normal setup save workflow."""
        detection = detection_codes or {}
        known = {condition.condition_id for condition in self._project.conditions}
        known_detection = {
            condition.condition_id for condition in self._project.conditions
            if condition.special_condition is not None
        }
        if condition_codes.keys() - known or detection.keys() - known_detection:
            raise DocumentError("The condition list changed. Reload Event Markers to refresh it.")
        conditions = []
        for condition in self._project.conditions:
            key = condition.condition_id
            updates: dict[str, object] = {}
            if key in condition_codes:
                updates["trigger_code"], updates["base_trigger_code"] = condition_codes[key]
            recipe = condition.special_condition
            if key in detection and recipe is not None and recipe.event_markers != detection[key]:
                updates["special_condition"] = _validated_copy(recipe, event_markers=detection[key])
            conditions.append(_validated_copy(condition, **updates) if updates else condition)
        triggers = _validated_copy(
            self._project.settings.triggers,
            marker_mode=marker_mode,
            oddball_trigger_code=oddball_code,
            fixation_lead_in_code=fixation_lead_in_code,
            allow_nonstandard_oddball_trigger_code=oddball_code != LOCKED_ODDBALL_TRIGGER_CODE,
        )
        settings = _validated_copy(self._project.settings, triggers=triggers)
        project = _validated_copy(self._project, settings=settings, conditions=conditions)
        if error := event_marker_assignment_error(project):
            raise DocumentError(error)
        if project != self._project:
            self._replace_project(project)

    def _with_new_image_marker_codes(self, project: ProjectFile) -> ProjectFile:
        """Give newly eligible image conditions unused base codes in an active map."""
        previously_eligible = {
            condition.condition_id for condition in self._project.conditions
            if supports_every_image_markers(self._project, condition)
        }
        activated = {
            condition.condition_id: condition.base_trigger_code for condition in project.conditions
            if condition.condition_id not in previously_eligible
            and supports_every_image_markers(project, condition)
        }
        if not activated:
            return project
        without_activated_codes = project.model_copy(update={
            "conditions": [
                condition.model_copy(update={"base_trigger_code": None})
                if condition.condition_id in activated else condition
                for condition in project.conditions
            ],
        })
        used = assigned_event_marker_codes(without_activated_codes)
        codes: dict[str, int] = {}
        for condition_id, code in activated.items():
            if code is not None and code not in used:
                codes[condition_id] = code
                used.add(code)
        available = (
            code for code in (*range(31, 100), *range(10, 31), *range(1, 10), *range(100, 256))
            if code not in used
        )
        for condition_id in activated:
            if condition_id in codes:
                continue
            code = next(available, None)
            if code is None:
                raise DocumentError("No EEG marker codes are available for new image conditions.")
            codes[condition_id] = code
        conditions = [
            _validated_copy(condition, base_trigger_code=codes[condition.condition_id])
            if condition.condition_id in codes else condition
            for condition in project.conditions
        ]
        return _validated_copy(project, conditions=conditions)

    def save(self, *, completed_setup: bool = False) -> None:
        """Persist the working project. Only Setup's final Save offers a rollback point."""

        self._project = self._persist_project_candidate(
            self._project, completed_setup=completed_setup
        )
        self._set_dirty(False)
        self.saved.emit()
        self.project_changed.emit()

    def _persist_project_candidate(
        self, project: ProjectFile, *, completed_setup: bool = False
    ) -> ProjectFile:
        """Use the normal atomic save workflow before adopting a validated draft."""

        project = cycle_based_project(project)
        if project.settings.triggers.marker_mode == "every_image":
            project = self._with_new_image_marker_codes(project)
        try:
            require_available_codes(project, self._project)
        except ValueError as error:
            raise DocumentError(str(error)) from error
        consistency_issues = validate_condition_repeat_cycle_consistency(project)
        if consistency_issues:
            raise DocumentError(
                _format_validation_report(ProjectValidationReport(issues=consistency_issues))
            )

        meta = _validated_copy(project.meta, updated_at=utc_now())
        project = _validated_copy(project, meta=meta)
        self._save_protocol(project, completed_setup=completed_setup)
        return project

    def _save_protocol(self, project: ProjectFile, *, completed_setup: bool = False) -> None:
        from fpvs_studio.runtime.participant_results import research_visits_by_version

        # Legacy launch seeds live in memory. Persist participant prefills without
        # changing the authored seed in the accepted setup.
        if (
            self._saved_project is not None
            and self._automatic_session_seed == project.settings.session.session_seed
            and self.setup_locked
        ):
            session = _validated_copy(
                project.settings.session,
                session_seed=self._saved_project.settings.session.session_seed,
            )
            settings = _validated_copy(project.settings, session=session)
            project = _validated_copy(project, settings=settings)
        if not self.project_file_path.exists():
            if (self._saved_project is not None or database_path(self.project_root).exists()
                    or research_visits_by_version(self.project_root)):
                raise DocumentError("Restore the saved project file before collecting data.")
            save_project_file(project, self.project_file_path)
            self._saved_project = project.model_copy(deep=True)
            if not completed_setup:
                return
        if self.setup_save_handler is not None:
            self.setup_save_handler(project, completed_setup)
        else:
            draft = self.prepare_protocol_change(project)
            commit_setup_change(
                self.project_root, project, draft, "", research_visits_by_version,
                save_version=False, completed_setup=completed_setup,
                setup_authorization=self.setup_edit_authorization,
            )
        self._saved_project = project.model_copy(deep=True)

    def prepare_protocol_change(
        self, project: ProjectFile, *, include_run_observations: bool = True
    ) -> ProtocolDraft:
        transient = self._automatic_session_seed == project.settings.session.session_seed
        return prepare_setup_change(
            self.project_root, project, transient_session_seed=transient,
            include_run_observations=include_run_observations,
            expected_project=self._saved_project,
        )

    def _persist_project_update(self, project: ProjectFile) -> None:
        project = self._persist_project_candidate(project)
        self._replace_project(project)
        self._set_dirty(False)
        self.saved.emit()

    def accept_separated_project(self, project: ProjectFile) -> None:
        """Adopt the saved AB-only result of an explicit legacy separation."""
        self._saved_project = project.model_copy(deep=True)
        self._replace_project(project)
        self._set_dirty(False)
        self.saved.emit()

    def accept_library_project_update(
        self, project: ProjectFile, manifest: StimulusManifest,
    ) -> None:
        """Adopt validated committed models before old editing controls are unlocked."""
        if (
            project.meta.project_id != self.project.meta.project_id
            or manifest.project_id != project.meta.project_id
            or project.experiment_category != self.project.experiment_category
        ):
            raise DocumentError("The updated models do not belong to this project.")
        self._project = cycle_based_project(project)
        self._saved_project = project.model_copy(deep=True)
        self._manifest = manifest
        self._last_session_plan = None
        self._image_normalization_scan_cache = None
        self._set_dirty(False)
        self.project_changed.emit()
        self.manifest_changed.emit()
        self.saved.emit()

    def export_config_file(self, path: Path, *, include_completed: bool = False) -> None:
        """Export the current project as a Studio `.fpvsconfig` file."""

        self.config_export_job(path, include_completed=include_completed)()

    def config_export_job(self, path: Path, *, include_completed: bool) -> Callable[[], Path]:
        """Capture neutral inputs so scanning retained visits can run off the GUI thread."""
        project_root = self._project_root
        project = self._project
        manifest = self._manifest

        def export() -> Path:
            completed_session_dir = None
            if include_completed:
                captured_config = find_latest_completed_toolbox_config(project_root)
                if captured_config is not None:
                    write_project_config(path, captured_config)
                    return path
                completed_session_dir = find_latest_completed_session_dir(project_root)
                if completed_session_dir is None:
                    raise DocumentError("No completed session exports were found for this project.")
            config = export_project_config(
                project, project_root, manifest=manifest,
                completed_session_dir=completed_session_dir,
            )
            write_project_config(path, config)
            return path

        return export

    def export_bundle_file(self, path: Path, *, project_name: str | None = None) -> None:
        """Export the saved project as a portable Studio `.fpvsbundle` file."""

        export_project_bundle(self._project_root, path, project_name=project_name)

    def export_group_summary_file(self, path: Path) -> Path:
        """Export the project-level group summary workbook to the selected path."""

        try:
            return write_group_summary(self._project_root, path)
        except ValueError as exc:
            raise DocumentError(str(exc)) from exc

    def refresh_participant_summary_if_stale(self) -> Path | None:
        """Refresh the participant results workbook when project records are newer."""

        try:
            return refresh_participant_summary_if_stale(self._project_root)
        except PermissionError as exc:
            raise DocumentError(
                "Participant results are out of date. Close participant_summary.xlsx "
                "in Excel, then choose View > Open Participant Results Workbook."
            ) from exc
        except OSError as exc:
            raise DocumentError(
                f"The participant results workbook could not be refreshed: {exc}"
            ) from exc

    def _apply_project_update(self, **updates: object) -> None:
        project = _validated_copy(self._project, **updates)
        self._replace_project(project)

    @property
    def setup_locked(self) -> bool:
        return read_setup_lock(self.project_root) is not None

    def _replace_project(self, project: ProjectFile) -> None:
        if project.settings.triggers.marker_mode == "every_image":
            project = self._with_new_image_marker_codes(project)
        if any(
            getattr(project, field) != getattr(self._project, field)
            for field in ProjectFile.model_fields
            if field not in {"meta", "manual_removed_electrodes"}
        ):
            self.require_setup_edit()
        if project.experiment_category != self._project.experiment_category:
            raise DocumentError("Experiment type is locked. Create a new experiment to change it.")
        try:
            require_available_codes(project, self._project)
        except ValueError as error:
            raise DocumentError(str(error)) from error
        old_conflicts = set(category_conflict_condition_ids(self._project))
        if set(category_conflict_condition_ids(project)) - old_conflicts:
            raise DocumentError(
                "Conditions must match the experiment type. "
                "Use separate experiments for FPVS Oddball Paradigm and Attentional-Blink."
            )
        if self._randomization_signature(project) != self.randomization_settings_signature():
            self._pending_randomization = None
            self._last_resolved_randomization = None
        self._project = project
        self._last_session_plan = None
        self._image_normalization_scan_cache = None
        self._set_dirty(True)
        self.project_changed.emit()

    def _set_dirty(self, dirty: bool) -> None:
        if self._dirty == dirty:
            return
        self._dirty = dirty
        self.dirty_changed.emit(dirty)
