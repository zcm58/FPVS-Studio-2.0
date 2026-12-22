"""Portable FPVS Studio project bundle import/export contracts.

Project bundles are ZIP-backed `.fpvsbundle` files that carry the editable project
source of truth plus stimulus assets. The bundle manifest validates archive integrity;
`project.json` and `stimuli/manifest.json` remain the canonical project contracts.
"""

from __future__ import annotations

import errno
import hashlib
import io
import logging
import re
import shutil
import stat
import struct
import tempfile
import time
import uuid
import zipfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from math import isfinite
from pathlib import Path, PurePosixPath
from threading import Event
from typing import Any, BinaryIO, Literal, cast

from pydantic import ConfigDict, Field, ValidationError, field_validator

from fpvs_studio import __version__
from fpvs_studio.core.compiler import CompileError, compile_session_plan
from fpvs_studio.core.compiler_limits import CompilationLimits
from fpvs_studio.core.condition_timing import resolve_condition_stream_timing
from fpvs_studio.core.enums import StimulusModality
from fpvs_studio.core.experiment_categories import require_valid_experiment_category
from fpvs_studio.core.library_installations import library_install_status, scan_library_projects
from fpvs_studio.core.library_origin import (
    LibraryProjectOrigin,
    origin_for_import,
    save_library_origin,
)
from fpvs_studio.core.masking import condition_masking, masking_placeholder_set_ids
from fpvs_studio.core.models import FPVSBaseModel, ProjectFile, validate_project_relative_path
from fpvs_studio.core.participant_portability import (
    FONT_DIGESTS,
    FONT_DIRECTORY,
    FONT_PATH,
    MAX_FONT_FILE_BYTES,
    participant_font_families,
    participant_font_payloads,
)
from fpvs_studio.core.paths import (
    MANIFEST_FILENAME,
    PROJECT_FILENAME,
    STIMULI_DIRNAME,
    app_data_dir,
    cache_dir,
    filesystem_path,
    logs_dir,
    project_dir,
    project_json_path,
    resolve_project_relative_path,
    runs_dir,
    slugify_project_name,
    stimuli_dir,
    stimulus_generated_variants_root,
    stimulus_manifest_path,
    stimulus_original_images_root,
    stimulus_variant_dirname,
    task_assets_root,
    validate_project_id,
)
from fpvs_studio.core.portable_paths import (
    portable_path_key,
    portable_path_spelling,
    validate_portable_path_inventory,
    validate_portable_relative_path,
)
from fpvs_studio.core.project_service import ProjectScaffold
from fpvs_studio.core.serialization import (
    load_project_file,
    model_to_json,
    project_from_json,
    read_json_file,
    replace_file_atomically,
    save_project_file,
)
from fpvs_studio.core.session_ordering import effective_condition_presentation_count
from fpvs_studio.core.setup_lock import (
    SetupLockError,
    install_transferred_setup_lock,
    is_valid_recovery_verifier,
    issue_setup_recovery,
    require_locked_setup_ready,
)
from fpvs_studio.core.study_versions import (
    _protocol,
    accepted_stimulus_digests,
    read_version_protocol,
)
from fpvs_studio.core.task_assets import SUPPORTED_TASK_ASSET_SUFFIXES, owned_image_references
from fpvs_studio.preprocessing.inspection import (
    MAX_BUNDLE_IMAGE_BYTES,
    SUPPORTED_SOURCE_SUFFIXES,
    ImageInspectionError,
    validate_image_files,
)
from fpvs_studio.preprocessing.manifest import write_stimulus_manifest
from fpvs_studio.preprocessing.models import StimulusManifest
from fpvs_studio.preprocessing.source_files import is_finder_metadata_file

PROJECT_BUNDLE_SUFFIX = ".fpvsbundle"
BUNDLE_MANIFEST_FILENAME = "fpvs_bundle.json"
_SETUP_LOCK_FILENAME = "fpvs_setup_lock.json"
_MAX_SETUP_LOCK_BYTES = 4096
IMPORT_STAGING_DIRNAME = "import-staging"
LOGGER = logging.getLogger(__name__)
_BUNDLE_FILENAME_RE = re.compile(r"[^a-z0-9]+")
_DEFAULT_VALIDATION_REFRESH_HZ = 60.0
MAX_BUNDLE_PAYLOAD_FILES = 50_000
MAX_BUNDLE_ARCHIVE_MEMBERS = MAX_BUNDLE_PAYLOAD_FILES + 256
MAX_BUNDLE_MANIFEST_BYTES = 16 * 1024 * 1024
MAX_BUNDLE_JSON_BYTES = 16 * 1024 * 1024
MAX_BUNDLE_DIRECTORY_BYTES = 64 * 1024 * 1024
MAX_BUNDLE_COMPILATION_RUNS = 1000
MAX_BUNDLE_COMPILATION_EVENTS = 100_000
MAX_BUNDLE_PROJECT_JSON_BYTES = 8 * 1024 * 1024
MAX_BUNDLE_STIMULUS_JSON_BYTES = 32 * 1024 * 1024
MAX_BUNDLE_FILE_BYTES = 4 * 1024 * 1024 * 1024
MAX_BUNDLE_TOTAL_UNCOMPRESSED_BYTES = 20 * 1024 * 1024 * 1024
MAX_BUNDLE_COMPRESSION_RATIO = 200.0
MIN_BUNDLE_COMPRESSION_CHECK_BYTES = 1024 * 1024
_FONT_SUFFIXES = frozenset({
    ".ttf", ".ttc", ".otf", ".otc", ".woff", ".woff2", ".eot", ".fon", ".fnt",
})
_ACTIVE_OR_ARCHIVE_SUFFIXES = frozenset({
    ".exe", ".dll", ".com", ".scr", ".cpl", ".sys", ".msi", ".msp", ".mst",
    ".msix", ".msixbundle", ".appx", ".appxbundle", ".bat", ".cmd", ".ps1",
    ".psm1", ".psd1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".hta",
    ".html", ".htm", ".xhtml", ".svg", ".svgz", ".mhtml", ".mht", ".lnk",
    ".url", ".website", ".scf", ".reg", ".inf", ".jar", ".class", ".py",
    ".pyw", ".pyc", ".pyo", ".sh", ".bash", ".zsh", ".fish", ".pl", ".rb",
    ".php", ".asp", ".aspx", ".jsp", ".wasm", ".zip", ".7z", ".rar", ".tar",
    ".gz", ".gzip", ".bz2", ".xz", ".tgz", ".tbz", ".tbz2", ".zst", ".lz",
    ".lzma", ".iso", ".img", ".vhd", ".vhdx", ".cab", ".fpvsbundle",
    ".ace", ".arj", ".rpm", ".deb", ".dmg", ".pkg", ".app", ".apk",
})

BundleExportStage = Literal["validate", "stimuli", "write", "complete"]
BundleExportProgressCallback = Callable[[BundleExportStage], None]
BundleImportStage = Literal["verify", "base", "oddball", "project", "complete"]
BundleImportProgressCallback = Callable[[BundleImportStage], None]


class ProjectBundleError(ValueError):
    """Raised when a project bundle cannot be created, read, or imported safely."""


class ProjectBundleCancelled(ProjectBundleError):
    """The caller cancelled a bundle operation before its final commit."""


def _check_cancelled(cancel_event: Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise ProjectBundleCancelled("Project bundle operation cancelled.")


def project_bundle_filename(project_name: str) -> str:
    """Return the default user-facing bundle filename for a project title."""

    normalized = _BUNDLE_FILENAME_RE.sub("", project_name.strip().lower())
    stem = normalized or "fpvsproject"
    return f"{stem}{PROJECT_BUNDLE_SUFFIX}"


class ProjectBundleProducer(FPVSBaseModel):
    """Application metadata for the bundle producer."""

    application: str = "FPVS Studio"
    version: str = __version__
    exported_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ProjectBundleProject(FPVSBaseModel):
    """Project identity snapshot stored in bundle metadata."""

    project_id: str
    name: str
    template_id: str


class ProjectBundleFileRecord(FPVSBaseModel):
    """One payload file included in a project bundle."""

    path: str
    size_bytes: int = Field(ge=0)
    sha256: str

    @field_validator("path")
    @classmethod
    def validate_path(cls, value: str) -> str:
        return validate_project_relative_path(value)

    @field_validator("sha256")
    @classmethod
    def validate_sha256(cls, value: str) -> str:
        if not re.fullmatch(r"[0-9a-f]{64}", value):
            raise ValueError("sha256 must be a 64-character lowercase hex digest.")
        return value


class ProjectBundleValidation(FPVSBaseModel):
    """Export-side validation summary captured in the bundle."""

    status: Literal["passed"] = "passed"
    validated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    refresh_hz: float = Field(gt=0)
    checks: list[str] = Field(default_factory=list)


class ProjectBundleManifest(FPVSBaseModel):
    """Top-level manifest stored as `fpvs_bundle.json` inside a bundle."""

    schema_version: Literal["1.0.0", "2.0.0"] = "1.0.0"
    producer: ProjectBundleProducer = Field(default_factory=ProjectBundleProducer)
    project: ProjectBundleProject
    validation: ProjectBundleValidation
    files: list[ProjectBundleFileRecord]
    participant_fonts: Literal["open-sans-v1"] | None = None

    @property
    def is_setup_locked(self) -> bool:
        return self.schema_version == "2.0.0"


class _BundleSetupLock(FPVSBaseModel):
    """Credentials metadata for a new local locked study, without a passcode verifier."""

    model_config = ConfigDict(hide_input_in_errors=True)

    source_version_id: uuid.UUID
    recovery_verifier: str

    @field_validator("recovery_verifier")
    @classmethod
    def validate_recovery_verifier(cls, value: str) -> str:
        if not is_valid_recovery_verifier(value):
            raise ValueError("Invalid setup recovery verifier.")
        return value


def export_locked_project_bundle(
    project_root: Path,
    bundle_path: Path,
    *,
    project_name: str | None = None,
    refresh_hz: float | None = None,
    progress_callback: BundleExportProgressCallback | None = None,
    cancel_event: Event | None = None,
) -> tuple[ProjectBundleManifest, str]:
    """Export the approved setup after the app has authorized this author action."""

    _check_cancelled(cancel_event)
    try:
        lock = require_locked_setup_ready(project_root, verify_stimuli=True)
    except SetupLockError as exc:
        raise ProjectBundleError(str(exc)) from exc
    if lock is None:
        raise ProjectBundleError("Lock the saved setup before exporting a locked project bundle.")
    code, verifier = issue_setup_recovery()
    setup_lock = _BundleSetupLock(
        source_version_id=uuid.UUID(lock.version_id), recovery_verifier=verifier,
    )
    bundle_manifest = export_project_bundle(
        project_root, bundle_path, project_name=project_name, refresh_hz=refresh_hz,
        progress_callback=progress_callback, cancel_event=cancel_event, _setup_lock=setup_lock,
    )
    return bundle_manifest, code


def export_project_bundle(
    project_root: Path,
    bundle_path: Path,
    *,
    project_name: str | None = None,
    refresh_hz: float | None = None,
    progress_callback: BundleExportProgressCallback | None = None,
    cancel_event: Event | None = None,
    library_safe: bool = False,
    _setup_lock: _BundleSetupLock | None = None,
) -> ProjectBundleManifest:
    """Validate and write a portable `.fpvsbundle` for one saved project."""

    project_root = filesystem_path(Path(project_root))
    bundle_path = filesystem_path(Path(bundle_path))
    _notify_export_progress(progress_callback, "validate")
    _check_cancelled(cancel_event)
    project = _load_project_for_bundle(project_root)
    manifest = _load_manifest_for_bundle(project_root)
    locked_snapshot = (
        (str(_setup_lock.source_version_id), manifest) if _setup_lock is not None else None
    )
    paths = _collect_bundle_file_paths(project_root)
    try:
        fonts = participant_font_payloads(project, project_root)
    except ValueError as exc:
        raise ProjectBundleError(str(exc)) from exc
    # A previously imported project can now use Arial only. Leave the working
    # tree intact, but never carry over unused or arbitrary font binaries.
    paths = [path for path in paths if path not in FONT_DIGESTS]
    relative_paths = _bundle_export_paths(project, manifest, [*paths, *fonts])
    if library_safe:
        _validate_library_inventory(project, manifest, set(relative_paths))
    payload_overrides = fonts.copy()
    if _setup_lock is not None:
        if library_safe:
            raise ProjectBundleError("Locked setup bundles are for private workstation transfer.")
        approved = read_version_protocol(project_root, str(_setup_lock.source_version_id))
        if approved != _protocol(project):
            raise ProjectBundleError("The setup changed during export. Review the locked setup.")
        payload_overrides[_SETUP_LOCK_FILENAME] = _setup_lock.model_dump_json().encode("utf-8")
        project = project.model_copy(update={"manual_removed_electrodes": {}})
    if project_name is not None:
        project, manifest = _bundle_identity_override(
            project,
            manifest,
            project_name=project_name,
        )
    if project_name is not None or _setup_lock is not None:
        payload_overrides.update(_bundle_contract_payloads(project, manifest))
    validation_refresh_hz = refresh_hz or project.settings.display.preferred_refresh_hz
    if validation_refresh_hz is None:
        validation_refresh_hz = _DEFAULT_VALIDATION_REFRESH_HZ

    _validate_bundle_source(
        project_root,
        project=project,
        manifest=manifest,
        refresh_hz=validation_refresh_hz,
        cancel_event=cancel_event,
        payload_paths=relative_paths,
    )
    _notify_export_progress(progress_callback, "stimuli")
    bundle_manifest = ProjectBundleManifest(
        schema_version="2.0.0" if _setup_lock is not None else "1.0.0",
        participant_fonts="open-sans-v1" if fonts else None,
        project=ProjectBundleProject(
            project_id=project.meta.project_id,
            name=project.meta.name,
            template_id=project.meta.template_id,
        ),
        validation=ProjectBundleValidation(
            refresh_hz=validation_refresh_hz,
            checks=[
                "project_json_loaded",
                "stimulus_manifest_loaded",
                "stimulus_paths_resolved",
                "session_compile_dry_run_passed",
                "payload_files_hashed",
            ],
        ),
        files=[],
    )
    _notify_export_progress(progress_callback, "write")
    bundle_manifest = _write_bundle_archive(
        project_root,
        bundle_path,
        bundle_manifest,
        relative_paths=(
            relative_paths if _setup_lock is None else [*relative_paths, _SETUP_LOCK_FILENAME]
        ),
        payload_overrides=payload_overrides,
        cancel_event=cancel_event,
        library_safe=library_safe,
        locked_snapshot=locked_snapshot,
    )
    _notify_export_progress(progress_callback, "complete")
    return bundle_manifest


def _notify_export_progress(
    progress_callback: BundleExportProgressCallback | None,
    stage: BundleExportStage,
) -> None:
    if progress_callback is not None:
        progress_callback(stage)


def _bundle_identity_override(
    project: ProjectFile,
    manifest: StimulusManifest,
    *,
    project_name: str,
) -> tuple[ProjectFile, StimulusManifest]:
    normalized_name = project_name.strip()
    if not normalized_name:
        raise ProjectBundleError("Export project name may not be empty.")
    project_id = slugify_project_name(normalized_name)
    try:
        validate_project_id(project_id)
    except ValueError as exc:
        raise ProjectBundleError(str(exc)) from exc
    updated_meta = project.meta.model_copy(
        update={"name": normalized_name, "project_id": project_id}
    )
    updated_project = project.model_copy(update={"meta": updated_meta})
    updated_manifest = manifest.model_copy(update={"project_id": project_id})
    return updated_project, updated_manifest


def _bundle_contract_payloads(
    project: ProjectFile,
    manifest: StimulusManifest,
) -> dict[str, bytes]:
    return {
        PROJECT_FILENAME: model_to_json(project).encode("utf-8"),
        f"{STIMULI_DIRNAME}/{MANIFEST_FILENAME}": model_to_json(manifest).encode("utf-8"),
    }


@contextmanager
def open_project_bundle_archive(bundle_path: Path) -> Iterator[zipfile.ZipFile]:
    """Bound archive directory allocation before the standard ZIP parser runs."""

    with filesystem_path(Path(bundle_path)).open("rb") as stream:
        _validate_archive_directory(stream)
        stream.seek(0)
        with zipfile.ZipFile(stream, mode="r") as archive:
            yield archive


def _validate_archive_directory(stream: BinaryIO) -> None:
    # CPython's bounded end-record reader handles ordinary ZIP and ZIP64 tails.
    # Match its directory offset calculation; never read the whole directory here.
    zip_format = cast(Any, zipfile)  # Private ZIP constants are absent from typeshed.
    end_record = zip_format._EndRecData(stream)
    if end_record is None:
        raise zipfile.BadZipFile("Missing ZIP end record.")
    directory_size = end_record[zip_format._ECD_SIZE]
    if directory_size > MAX_BUNDLE_DIRECTORY_BYTES:
        raise ProjectBundleError("Project bundle archive directory exceeds its byte limit.")
    directory_end = end_record[zip_format._ECD_LOCATION]
    if end_record[zip_format._ECD_SIGNATURE] == zip_format.stringEndArchive64:
        # Older 3.10 patch releases report the ordinary EOCD location; newer ones
        # report the ZIP64 EOCD location. Inspect the record, not Python's version.
        stream.seek(directory_end)
        signature = stream.read(4)
        if signature == zip_format.stringEndArchive:
            directory_end -= (
                zip_format.sizeEndCentDir64 + zip_format.sizeEndCentDir64Locator
            )
        elif signature != zip_format.stringEndArchive64:
            raise zipfile.BadZipFile("Invalid ZIP64 directory end record.")
    directory_start = directory_end - directory_size
    if directory_start < 0:
        raise zipfile.BadZipFile("Invalid ZIP directory offset.")
    stream.seek(directory_start)
    remaining = directory_size
    member_count = 0
    while remaining:
        header = stream.read(46)
        if len(header) != 46 or header[:4] != b"PK\x01\x02":
            raise zipfile.BadZipFile("Invalid ZIP directory record.")
        compression = struct.unpack_from("<H", header, 10)[0]
        if compression not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}:
            raise ProjectBundleError("Project bundle uses unsupported ZIP compression.")
        name_size, extra_size, comment_size = struct.unpack_from("<3H", header, 28)
        record_size = 46 + name_size + extra_size + comment_size
        if record_size > remaining:
            raise zipfile.BadZipFile("Truncated ZIP directory record.")
        member_count += 1
        if member_count > MAX_BUNDLE_ARCHIVE_MEMBERS:
            raise ProjectBundleError("Project bundle contains too many archive members.")
        stream.seek(record_size - 46, io.SEEK_CUR)
        remaining -= record_size
    if member_count != end_record[zip_format._ECD_ENTRIES_TOTAL]:
        raise zipfile.BadZipFile("ZIP directory member count does not match its end record.")


def read_project_bundle_manifest(bundle_path: Path) -> ProjectBundleManifest:
    """Read and validate `fpvs_bundle.json` from a `.fpvsbundle` archive."""

    try:
        with open_project_bundle_archive(bundle_path) as archive:
            _validated_archive_file_paths(archive)
            bundle_manifest = _read_bundle_manifest_from_archive(archive)
            _validate_bundle_resource_limits(archive, bundle_manifest)
            return bundle_manifest
    except ProjectBundleError:
        raise
    except OSError as exc:
        raise _bundle_io_error(exc, bundle_path) from exc
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError) as exc:
        raise ProjectBundleError(f"Unable to read project bundle: {bundle_path}") from exc


def import_project_bundle(
    bundle_path: Path,
    fpvs_root_dir: Path,
    *,
    progress_callback: BundleImportProgressCallback | None = None,
    cancel_event: Event | None = None,
    library_origin: LibraryProjectOrigin | None = None,
    library_safe: bool = False,
    expected_manifest: ProjectBundleManifest | None = None,
) -> ProjectScaffold:
    """Import a `.fpvsbundle` into a new project folder under the FPVS Studio root."""

    bundle_path = Path(bundle_path)
    fpvs_root_dir = Path(fpvs_root_dir)
    staging_parent = app_data_dir(fpvs_root_dir) / IMPORT_STAGING_DIRNAME
    stage_dir = staging_parent / f"bundle-{uuid.uuid4().hex}"
    staged_project_root = filesystem_path(stage_dir / "project")
    try:
        _notify_import_progress(progress_callback, "verify")
        _check_cancelled(cancel_event)
        if library_origin is not None and library_origin.bundle_sha256 is not None:
            digest = hashlib.sha256()
            with filesystem_path(bundle_path).open("rb") as archive_bytes:
                for chunk in iter(lambda: archive_bytes.read(65536), b""):
                    _check_cancelled(cancel_event)
                    digest.update(chunk)
            if digest.hexdigest() != library_origin.bundle_sha256:
                raise ProjectBundleError("Library bundle does not match its origin checksum.")
        staged_project_root.mkdir(parents=True, exist_ok=False)
        bundle_manifest = _extract_bundle_to_staging(
            bundle_path, staged_project_root, cancel_event=cancel_event,
            library_safe=library_safe or library_origin is not None,
            expected_manifest=expected_manifest,
        )
        project = _load_project_for_bundle(staged_project_root)
        manifest = _load_manifest_for_bundle(staged_project_root)
        placeholders = _validate_bundle_references(
            project, manifest, [record.path for record in bundle_manifest.files],
        )
        _notify_import_progress(progress_callback, "base")
        _check_cancelled(cancel_event)
        _validate_condition_role_source_dirs(
            staged_project_root,
            project=project,
            role="base", placeholders=placeholders,
        )
        _notify_import_progress(progress_callback, "oddball")
        _check_cancelled(cancel_event)
        _validate_condition_role_source_dirs(
            staged_project_root,
            project=project,
            role="oddball", placeholders=placeholders,
        )
        _validate_condition_role_source_dirs(
            staged_project_root, project=project, role="t2", placeholders=placeholders,
        )
        _validate_condition_role_source_dirs(
            staged_project_root, project=project, role="isi", placeholders=placeholders,
        )
        _validate_bundle_source(
            staged_project_root,
            project=project,
            manifest=manifest,
            refresh_hz=bundle_manifest.validation.refresh_hz,
            cancel_event=cancel_event,
            payload_paths=[record.path for record in bundle_manifest.files],
        )
        _notify_import_progress(progress_callback, "project")
        _check_cancelled(cancel_event)
        target_dir, project_id = _unique_import_project_dir(
            fpvs_root_dir,
            project.meta.project_id,
        )
        if project_id != project.meta.project_id:
            project, manifest = _rewrite_imported_project_id(
                staged_project_root,
                project=project,
                manifest=manifest,
                project_id=project_id,
            )
        _ensure_import_project_structure(staged_project_root)
        if bundle_manifest.is_setup_locked:
            setup_lock_path = staged_project_root / _SETUP_LOCK_FILENAME
            try:
                setup_lock = read_json_file(
                    setup_lock_path, _BundleSetupLock, maximum_bytes=_MAX_SETUP_LOCK_BYTES,
                )
            except (ValueError, OSError) as exc:
                raise ProjectBundleError(
                    "The locked project bundle recovery record is invalid."
                ) from exc
            setup_lock_path.unlink()
            try:
                install_transferred_setup_lock(
                    staged_project_root, setup_lock.recovery_verifier,
                    source_version_id=str(setup_lock.source_version_id),
                )
            except SetupLockError as exc:
                raise ProjectBundleError(str(exc)) from exc
        if library_origin is not None:
            save_library_origin(
                staged_project_root, origin_for_import(library_origin, project.meta.project_id),
            )
        if filesystem_path(target_dir).exists():
            raise ProjectBundleError(f"Imported project target already exists: {target_dir}")
        filesystem_path(target_dir.parent).mkdir(parents=True, exist_ok=True)
        _check_cancelled(cancel_event)
        # This rename is the commit boundary; later cancellation cannot undo a project.
        if library_origin is not None and library_origin.installed_version is not None:
            try:
                installed = library_install_status(
                    scan_library_projects(fpvs_root_dir, cancel_event=cancel_event),
                    service_url=library_origin.service_url, item_id=library_origin.item_id,
                    version=library_origin.installed_version,
                )
            except InterruptedError as error:
                raise ProjectBundleCancelled(str(error)) from error
            if installed.state == "installed":
                raise ProjectBundleError(installed.message)
        for delay in (0.01, 0.02, 0.04, 0.08, None):
            _check_cancelled(cancel_event)
            if filesystem_path(target_dir).exists():
                raise ProjectBundleError(f"Imported project target already exists: {target_dir}")
            try:
                staged_project_root.rename(filesystem_path(target_dir))
                break
            except OSError as exc:
                if getattr(exc, "winerror", None) not in {5, 32, 33} or delay is None:
                    raise
                LOGGER.debug(
                    "Windows bundle commit lock for %s; retrying in %.2f s", target_dir, delay,
                )
                if cancel_event is None:
                    time.sleep(delay)
                else:
                    cancel_event.wait(delay)
        _notify_import_progress(progress_callback, "complete")
        return ProjectScaffold(project_root=target_dir, project=project)
    except ProjectBundleError:
        raise
    except OSError as exc:
        raise _bundle_io_error(exc, bundle_path) from exc
    except Exception as exc:
        raise ProjectBundleError(f"Unable to import project bundle: {bundle_path}") from exc
    finally:
        if filesystem_path(stage_dir).exists():
            shutil.rmtree(filesystem_path(stage_dir), ignore_errors=True)


def _bundle_io_error(error: OSError, bundle_path: Path) -> ProjectBundleError:
    if error.errno == errno.ENOSPC or getattr(error, "winerror", None) == 112:
        return ProjectBundleError(
            "Not enough free disk space for this bundle. Free space on the Studio Root "
            "Folder drive and try again."
        )
    if error.errno in {errno.EACCES, errno.EPERM} or getattr(error, "winerror", None) == 5:
        return ProjectBundleError(
            "Bundle access was denied. Check that the bundle is readable and the Studio "
            "Root Folder is writable, then try again."
        )
    return ProjectBundleError(f"Unable to access project bundle or destination: {bundle_path}")


def _notify_import_progress(
    progress_callback: BundleImportProgressCallback | None,
    stage: BundleImportStage,
) -> None:
    if progress_callback is not None:
        progress_callback(stage)


def _load_project_for_bundle(project_root: Path) -> ProjectFile:
    path = project_json_path(project_root)
    if not filesystem_path(path).is_file():
        raise ProjectBundleError(f"Project bundle export requires {PROJECT_FILENAME}.")
    try:
        return load_project_file(path, maximum_bytes=MAX_BUNDLE_PROJECT_JSON_BYTES)
    except ValueError as exc:
        raise ProjectBundleError(f"Invalid bundle project JSON: {exc}") from exc
    except Exception as exc:
        raise ProjectBundleError(f"Unable to load project file for bundle: {path}") from exc


def _load_manifest_for_bundle(project_root: Path) -> StimulusManifest:
    path = stimulus_manifest_path(project_root)
    if not filesystem_path(path).is_file():
        raise ProjectBundleError("Project bundle export requires stimuli/manifest.json.")
    try:
        return read_json_file(
            path, StimulusManifest, maximum_bytes=MAX_BUNDLE_STIMULUS_JSON_BYTES,
        )
    except ValueError as exc:
        raise ProjectBundleError(f"Invalid bundle stimulus manifest: {exc}") from exc
    except Exception as exc:
        raise ProjectBundleError(f"Unable to load stimulus manifest for bundle: {path}") from exc


def _extract_bundle_to_staging(
    bundle_path: Path,
    staged_project_root: Path,
    *,
    cancel_event: Event | None = None,
    library_safe: bool = False,
    expected_manifest: ProjectBundleManifest | None = None,
) -> ProjectBundleManifest:
    try:
        with open_project_bundle_archive(bundle_path) as archive:
            archive_paths = _validated_archive_file_paths(archive)
            bundle_manifest = _read_bundle_manifest_from_archive(archive)
            if expected_manifest is not None and bundle_manifest != expected_manifest:
                raise ProjectBundleError(
                    "The bundle changed after review. Review it again before importing."
                )
            expected_paths = {
                BUNDLE_MANIFEST_FILENAME,
                *(record.path for record in bundle_manifest.files),
            }
            if archive_paths != expected_paths:
                missing = sorted(expected_paths - archive_paths)
                unexpected = sorted(archive_paths - expected_paths)
                details: list[str] = []
                if missing:
                    details.append("missing: " + ", ".join(missing))
                if unexpected:
                    details.append("unexpected: " + ", ".join(unexpected))
                raise ProjectBundleError(
                    "Project bundle contents do not match fpvs_bundle.json"
                    + (f" ({'; '.join(details)})" if details else ".")
                )
            _validate_bundle_resource_limits(archive, bundle_manifest)
            if library_safe:
                if bundle_manifest.is_setup_locked:
                    raise ProjectBundleError(
                        "Locked setup bundles are for private workstation transfer."
                    )
                _validate_library_archive(archive, bundle_manifest, cancel_event=cancel_event)
            for record in bundle_manifest.files:
                _check_cancelled(cancel_event)
                _extract_verified_record(
                    archive, record, staged_project_root, cancel_event=cancel_event,
                )
            return bundle_manifest
    except ProjectBundleError:
        raise
    except OSError as exc:
        raise _bundle_io_error(exc, bundle_path) from exc
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError) as exc:
        raise ProjectBundleError(f"Unable to read project bundle: {bundle_path}") from exc


def _read_bundle_manifest_from_archive(
    archive: zipfile.ZipFile,
) -> ProjectBundleManifest:
    matching_infos = [
        info
        for info in archive.infolist()
        if info.filename == BUNDLE_MANIFEST_FILENAME and not info.is_dir()
    ]
    if not matching_infos:
        raise ProjectBundleError("Project bundle is missing fpvs_bundle.json.")
    if len(matching_infos) != 1:
        raise ProjectBundleError("Project bundle contains duplicate fpvs_bundle.json files.")
    manifest_info = matching_infos[0]
    _validate_archive_entry_resource_limits(
        manifest_info,
        label=BUNDLE_MANIFEST_FILENAME,
        maximum_size=MAX_BUNDLE_MANIFEST_BYTES,
    )
    try:
        raw_payload = archive.read(manifest_info)
    except (OSError, RuntimeError, NotImplementedError, zipfile.BadZipFile) as exc:
        raise ProjectBundleError("Unable to read fpvs_bundle.json.") from exc
    try:
        return ProjectBundleManifest.model_validate_json(raw_payload)
    except ValidationError as exc:
        raise ProjectBundleError(f"Project bundle manifest failed validation: {exc}") from exc


def _validated_archive_file_paths(archive: zipfile.ZipFile) -> set[str]:
    _validate_archive_member_count(archive)
    paths: set[str] = set()
    directories: set[str] = set()
    for info in archive.infolist():
        normalized = _validate_archive_member_name(info.filename)
        _validate_archive_file_type(info)
        if info.is_dir():
            directories.add(normalized)
            continue
        if normalized in paths:
            raise ProjectBundleError(f"Project bundle contains duplicate file: {normalized}")
        paths.add(normalized)
    _validate_portable_bundle_paths(paths, directory_paths=directories)
    return paths


def _validate_archive_member_count(archive: zipfile.ZipFile) -> None:
    member_count = len(archive.infolist())
    if member_count > MAX_BUNDLE_ARCHIVE_MEMBERS:
        raise ProjectBundleError(
            "Project bundle contains too many archive members "
            f"({member_count:,}; limit {MAX_BUNDLE_ARCHIVE_MEMBERS:,})."
        )


def _validate_bundle_resource_limits(
    archive: zipfile.ZipFile,
    bundle_manifest: ProjectBundleManifest,
) -> None:
    _validate_bundle_manifest_resource_limits(bundle_manifest)
    for record in bundle_manifest.files:
        try:
            info = archive.getinfo(record.path)
        except KeyError as exc:
            raise ProjectBundleError(
                f"Project bundle is missing payload file: {record.path}"
            ) from exc
        if info.file_size != record.size_bytes:
            raise ProjectBundleError(f"Project bundle file size mismatch: {record.path}")
        _validate_archive_entry_resource_limits(
            info,
            label=record.path,
            maximum_size=_payload_byte_limit(record.path),
        )


def _validate_bundle_manifest_resource_limits(
    bundle_manifest: ProjectBundleManifest,
) -> None:
    records = bundle_manifest.files
    if len(records) > MAX_BUNDLE_PAYLOAD_FILES:
        raise ProjectBundleError(
            "Project bundle contains too many payload files "
            f"({len(records):,}; limit {MAX_BUNDLE_PAYLOAD_FILES:,})."
        )

    record_paths = [record.path for record in records]
    if len(record_paths) != len(set(record_paths)):
        raise ProjectBundleError("Project bundle manifest contains duplicate payload paths.")
    _validate_portable_bundle_paths(record_paths)
    if (_SETUP_LOCK_FILENAME in record_paths) != bundle_manifest.is_setup_locked:
        raise ProjectBundleError(
            "Project bundle setup lock record does not match its format version."
        )
    if BUNDLE_MANIFEST_FILENAME in record_paths:
        raise ProjectBundleError(
            "Project bundle manifest may not list fpvs_bundle.json as a payload file."
        )
    archived_fonts = {
        record.path: record.sha256 for record in records if record.path in FONT_DIGESTS
    }
    if archived_fonts != (FONT_DIGESTS if bundle_manifest.participant_fonts else {}):
        raise ProjectBundleError(
            "Bundle contains a missing, undeclared or unrecognized Open Sans font or license."
        )

    total_size = 0
    for record in records:
        total_size += record.size_bytes
        _validate_payload_size(record.path, record.size_bytes, total_size)


def _validate_payload_size(path: str, size: int, total_size: int) -> None:
    if path in {PROJECT_FILENAME, f"{STIMULI_DIRNAME}/{MANIFEST_FILENAME}"}:
        if size > MAX_BUNDLE_JSON_BYTES:
            raise ProjectBundleError(
                f"Project bundle metadata exceeds the {MAX_BUNDLE_JSON_BYTES:,}-byte limit: {path}"
            )
    maximum = _payload_byte_limit(path)
    if size > maximum:
        raise ProjectBundleError(
            "Project bundle file exceeds the "
            f"{maximum:,}-byte limit: {path}"
        )
    if total_size > MAX_BUNDLE_TOTAL_UNCOMPRESSED_BYTES:
        raise ProjectBundleError(
            "Project bundle expands beyond the total uncompressed-size limit "
            f"of {MAX_BUNDLE_TOTAL_UNCOMPRESSED_BYTES:,} bytes."
        )


def _validate_archive_entry_resource_limits(
    info: zipfile.ZipInfo,
    *,
    label: str,
    maximum_size: int,
) -> None:
    _validate_archive_file_type(info)
    if info.file_size > maximum_size:
        raise ProjectBundleError(
            f"Project bundle file exceeds the {maximum_size:,}-byte limit: {label}"
        )
    if info.file_size < MIN_BUNDLE_COMPRESSION_CHECK_BYTES:
        return
    if info.compress_size <= 0:
        raise ProjectBundleError(f"Project bundle file has an unsafe compression ratio: {label}")
    compression_ratio = info.file_size / info.compress_size
    if compression_ratio > MAX_BUNDLE_COMPRESSION_RATIO:
        raise ProjectBundleError(
            "Project bundle file has an unsafe compression ratio "
            f"({compression_ratio:.1f}:1; limit {MAX_BUNDLE_COMPRESSION_RATIO:.1f}:1): "
            f"{label}"
        )


def _validate_archive_member_name(name: str) -> str:
    if "\\" in name:
        raise ProjectBundleError(f"Project bundle contains unsafe member path: {name}")
    path = PurePosixPath(name)
    if (
        not name
        or path.is_absolute()
        or any(part in {"", ".", ".."} for part in path.parts)
        or any(":" in part for part in path.parts)
    ):
        raise ProjectBundleError(f"Project bundle contains unsafe member path: {name}")
    normalized = path.as_posix()
    try:
        validate_portable_relative_path(normalized)
    except ValueError as error:
        raise ProjectBundleError(str(error)) from error
    if normalized in {BUNDLE_MANIFEST_FILENAME, _SETUP_LOCK_FILENAME}:
        return normalized
    validate_project_relative_path(normalized)
    if normalized != PROJECT_FILENAME and not normalized.startswith("stimuli/"):
        raise ProjectBundleError(f"Project bundle contains unsupported member: {name}")
    if normalized not in FONT_DIGESTS and not name.endswith("/") and (
        normalized.casefold().startswith(f"{FONT_DIRECTORY}/")
        or path.suffix.lower() in _FONT_SUFFIXES
    ):
        raise ProjectBundleError(f"Project bundle contains an unsupported font asset: {name}")
    if PurePosixPath(path.name.rstrip(". ")).suffix.lower() in _ACTIVE_OR_ARCHIVE_SUFFIXES:
        raise ProjectBundleError(f"Project bundle contains active or archive payload: {name}")
    return normalized


def _payload_byte_limit(path: str) -> int:
    if path == _SETUP_LOCK_FILENAME:
        return _MAX_SETUP_LOCK_BYTES
    if path in FONT_DIGESTS:
        return MAX_FONT_FILE_BYTES
    if path == PROJECT_FILENAME:
        return MAX_BUNDLE_PROJECT_JSON_BYTES
    if path == f"{STIMULI_DIRNAME}/{MANIFEST_FILENAME}":
        return MAX_BUNDLE_STIMULUS_JSON_BYTES
    if PurePosixPath(path).suffix.lower() in SUPPORTED_SOURCE_SUFFIXES:
        return min(MAX_BUNDLE_FILE_BYTES, MAX_BUNDLE_IMAGE_BYTES)
    return MAX_BUNDLE_FILE_BYTES


def _validate_archive_file_type(info: zipfile.ZipInfo) -> None:
    if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        raise ProjectBundleError(
            f"Project bundle contains an unsupported compression method: {info.filename}"
        )
    mode = stat.S_IFMT(info.external_attr >> 16)
    expected = stat.S_IFDIR if info.is_dir() else stat.S_IFREG
    if mode not in (0, expected) or (info.create_system == 0 and info.external_attr & 0x400):
        raise ProjectBundleError(f"Project bundle contains a link or special file: {info.filename}")
    if info.flag_bits & 1:
        raise ProjectBundleError(f"Project bundle contains an encrypted file: {info.filename}")


def _validate_library_inventory(
    project: ProjectFile, manifest: StimulusManifest, paths: set[str],
) -> None:
    """Allow declared images, approved fonts and the two contracts in a Library payload.

    Source/variant directories remain valid declarations for older projects whose
    compiler resolves images from folders rather than populated manifest entries.
    Ordinary archival bundles may retain additional research provenance.
    """
    contracts = {PROJECT_FILENAME, f"{STIMULI_DIRNAME}/{MANIFEST_FILENAME}"}
    if not contracts <= paths:
        raise ProjectBundleError("Library bundle requires project.json and stimuli/manifest.json.")
    declared = {
        path for entry in manifest.sets for asset in entry.assets
        for path in (
            asset.source.relative_path, *(item.relative_path for item in asset.derivatives),
        )
    }
    declared.update(path for _owner, path in owned_image_references(
        project.task_modules, project.condition_modifiers,
    ))
    directories: set[str] = set()
    placeholders = masking_placeholder_set_ids(project, manifest)
    for stimulus_set in project.stimulus_sets:
        if stimulus_set.set_id in placeholders or stimulus_set.modality != StimulusModality.IMAGE:
            continue
        if stimulus_set.source_dir is not None:
            directories.add(validate_project_relative_path(stimulus_set.source_dir))
        variants = set(stimulus_set.available_variants)
        variants.update(
            condition.stimulus_variant for condition in project.conditions
            if stimulus_set.set_id in {
                condition.base_stimulus_set_id, condition.oddball_stimulus_set_id,
                condition.t2_stimulus_set_id, condition.isi_stimulus_set_id,
            }
        )
        directories.update(
            f"stimuli/generated-variants/{stimulus_set.set_id}/{stimulus_variant_dirname(v.value)}"
            for v in variants
        )
    for path in sorted(paths - contracts - FONT_DIGESTS.keys()):
        _validate_archive_member_name(path)
        if (
            not path.startswith("stimuli/")
            or PurePosixPath(path).suffix.lower() not in SUPPORTED_TASK_ASSET_SUFFIXES
            or (path not in declared and PurePosixPath(path).parent.as_posix() not in directories)
        ):
            raise ProjectBundleError(f"Library bundle contains an unexpected stimulus file: {path}")


def _validate_font_references(project: ProjectFile, paths: set[str]) -> None:
    # Legacy studies can rely on the copy shipped with Studio instead.
    if FONT_PATH in paths and "Open Sans" not in participant_font_families(project):
        raise ProjectBundleError("Project bundle includes an unused Open Sans font.")


def _validate_library_archive(
    archive: zipfile.ZipFile, bundle_manifest: ProjectBundleManifest,
    *, cancel_event: Event | None,
) -> None:
    records = {record.path: record for record in bundle_manifest.files}

    def read_contract(path: str) -> bytes:
        record = records.get(path)
        if record is None:
            raise ProjectBundleError(f"Library bundle is missing {path}.")
        _check_cancelled(cancel_event)
        with archive.open(path) as handle:
            payload = handle.read(_payload_byte_limit(path) + 1)
        _check_cancelled(cancel_event)
        if (
            len(payload) != record.size_bytes
            or hashlib.sha256(payload).hexdigest() != record.sha256
        ):
            raise ProjectBundleError(f"Project bundle checksum or size mismatch: {path}")
        return payload

    try:
        project = project_from_json(read_contract(PROJECT_FILENAME))
        manifest = StimulusManifest.model_validate_json(
            read_contract(f"{STIMULI_DIRNAME}/{MANIFEST_FILENAME}"),
        )
        _validate_bundle_references(project, manifest, list(records))
        _validate_library_inventory(project, manifest, set(records))
    except ProjectBundleError:
        raise
    except (ValueError, RecursionError) as exc:
        raise ProjectBundleError(f"Invalid Library bundle: {exc}") from exc


def validate_project_bundle(
    bundle_path: Path, *, cancel_event: Event | None = None,
) -> ProjectBundleManifest:
    """Fully validate Library bytes in private staging without installing a project."""
    _check_cancelled(cancel_event)
    with tempfile.TemporaryDirectory(prefix="fpvs-bundle-check-") as temporary:
        root = filesystem_path(Path(temporary))
        manifest = _extract_bundle_to_staging(
            bundle_path, root, cancel_event=cancel_event, library_safe=True,
        )
        _validate_bundle_source(
            root, project=_load_project_for_bundle(root), manifest=_load_manifest_for_bundle(root),
            refresh_hz=manifest.validation.refresh_hz, cancel_event=cancel_event,
            payload_paths=[record.path for record in manifest.files],
        )
        return manifest


def _extract_verified_record(
    archive: zipfile.ZipFile,
    record: ProjectBundleFileRecord,
    staged_project_root: Path,
    *,
    cancel_event: Event | None = None,
) -> None:
    destination_path = _staged_destination_path(staged_project_root, record.path)
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    size = 0
    with archive.open(record.path, mode="r") as source, destination_path.open("xb") as target:
        for chunk in iter(lambda: source.read(65536), b""):
            _check_cancelled(cancel_event)
            size += len(chunk)
            if size > record.size_bytes or size > _payload_byte_limit(record.path):
                raise ProjectBundleError(f"Project bundle file size mismatch: {record.path}")
            digest.update(chunk)
            target.write(chunk)
    if size != record.size_bytes:
        raise ProjectBundleError(f"Project bundle file size mismatch: {record.path}")
    if digest.hexdigest() != record.sha256:
        raise ProjectBundleError(f"Project bundle checksum mismatch: {record.path}")


def _staged_destination_path(staged_project_root: Path, relative_path: str) -> Path:
    try:
        return resolve_project_relative_path(staged_project_root, relative_path)
    except ValueError as exc:
        raise ProjectBundleError(f"Project bundle path escapes staging: {relative_path}") from exc


def _validate_bundle_compilation_budget(project: ProjectFile, *, refresh_hz: float) -> None:
    # Reserve an extra occurrence only where masking can add a catch trial.
    occurrences = {
        condition.condition_id: effective_condition_presentation_count(project, condition)
        + int(condition_masking(project, condition) is not None)
        for condition in project.conditions
    }
    run_count = sum(occurrences.values())
    if run_count > MAX_BUNDLE_COMPILATION_RUNS:
        raise ProjectBundleError("Project bundle compilation workload exceeds the run limit.")
    event_count = 0
    for condition in project.conditions:
        seconds = condition.stream_duration_seconds
        if seconds is not None and (
            not isfinite(seconds) or seconds > CompilationLimits().max_total_frames / refresh_hz
        ):
            raise ProjectBundleError("Project bundle compilation workload exceeds the frame limit.")
        try:
            slots = resolve_condition_stream_timing(project, condition, refresh_hz).total_stimuli
        except (ValueError, OverflowError) as exc:
            raise ProjectBundleError(f"Invalid condition stream timing: {exc}") from exc
        masking = condition_masking(project, condition)
        # Masking emits overlays, target/mask events and optional markers per slot.
        weight = len(masking.base_overlays) + 4 if masking is not None else 1
        event_count += slots * weight * occurrences[condition.condition_id]
        if event_count > MAX_BUNDLE_COMPILATION_EVENTS:
            raise ProjectBundleError("Project bundle compilation workload exceeds the event limit.")
    fixation = project.settings.fixation_task
    targets = (
        fixation.target_count_max if fixation.target_count_mode == "randomized"
        else fixation.changes_per_sequence
    )
    if fixation.enabled and targets * run_count > MAX_BUNDLE_COMPILATION_EVENTS:
        raise ProjectBundleError("Project bundle compilation workload exceeds the fixation limit.")


def _validate_bundle_source(
    project_root: Path,
    *,
    project: ProjectFile,
    manifest: StimulusManifest,
    refresh_hz: float,
    cancel_event: Event | None = None,
    payload_paths: list[str] | None = None,
) -> None:
    _check_cancelled(cancel_event)
    _validate_bundle_compilation_budget(project, refresh_hz=refresh_hz)
    try:
        require_valid_experiment_category(project)
    except ValueError as exc:
        raise ProjectBundleError(str(exc)) from exc
    if not project_root.is_dir():
        raise ProjectBundleError(f"Project root does not exist: {project_root}")
    if manifest.project_id != project.meta.project_id:
        raise ProjectBundleError(
            "Stimulus manifest project_id does not match project.json project_id."
        )
    for reference, directory_set_id in _bundle_references(project, manifest):
        name = PurePosixPath(reference).name
        if directory_set_id is None and (name == ".DS_Store" or name.startswith("._")):
            candidate = _resolve_existing_relative_file(project_root, reference)
            if is_finder_metadata_file(candidate):
                raise ProjectBundleError(
                    f"Explicit image reference identifies Finder metadata: {reference}. "
                    "Replace it with an actual image and update the reference before exporting."
                )
    placeholders = _validate_bundle_references(
        project, manifest,
        payload_paths if payload_paths is not None else _bundle_export_paths(
            project, manifest, _collect_bundle_file_paths(project_root),
        ),
    )
    for stimulus_set in project.stimulus_sets:
        _check_cancelled(cancel_event)
        if stimulus_set.source_dir is None or stimulus_set.set_id in placeholders:
            continue
        source_dir = _resolve_existing_relative_dir(project_root, stimulus_set.source_dir)
        if not any(path.is_file() for path in filesystem_path(source_dir).iterdir()):
            raise ProjectBundleError(
                f"Stimulus set '{stimulus_set.name}' does not contain any files."
            )
    for manifest_set in manifest.sets:
        if manifest_set.set_id in placeholders:
            continue
        _resolve_existing_relative_dir(project_root, manifest_set.source_dir)
        for asset in manifest_set.assets:
            _check_cancelled(cancel_event)
            _resolve_existing_relative_file(project_root, asset.source.relative_path)
            for derivative in asset.derivatives:
                _resolve_existing_relative_file(project_root, derivative.relative_path)
    try:
        task_paths = owned_image_references(project.task_modules, project.condition_modifiers)
    except ValueError as exc:
        raise ProjectBundleError(str(exc)) from exc
    for _owner, task_path in task_paths:
        _check_cancelled(cancel_event)
        _resolve_existing_relative_file(project_root, task_path)
    try:
        validate_image_files(
            (path for path in filesystem_path(stimuli_dir(project_root)).rglob("*")
             if path.is_file() and path.suffix.lower() in SUPPORTED_SOURCE_SUFFIXES
             and not is_finder_metadata_file(path)),
            cancel_check=lambda: _check_cancelled(cancel_event),
        )
    except ImageInspectionError as exc:
        raise ProjectBundleError(f"Bundle stimulus validation failed: {exc}") from exc
    try:
        _check_cancelled(cancel_event)
        compile_session_plan(
            project,
            refresh_hz=refresh_hz,
            project_root=project_root,
            manifest=manifest,
            limits=CompilationLimits(),
            cancel_check=lambda: _check_cancelled(cancel_event),
        )
    except CompileError as exc:
        raise ProjectBundleError(f"Project did not pass bundle compile validation: {exc}") from exc
    _check_cancelled(cancel_event)


def _validate_condition_role_source_dirs(
    project_root: Path,
    *,
    project: ProjectFile,
    role: Literal["base", "oddball", "t2", "isi"],
    placeholders: set[str],
) -> None:
    stimulus_sets_by_id = {
        stimulus_set.set_id: stimulus_set for stimulus_set in project.stimulus_sets
    }
    set_ids = {
        getattr(condition, f"{role}_stimulus_set_id")
        for condition in project.conditions
    }
    for set_id in sorted(set_ids - {None} - placeholders):
        stimulus_set = stimulus_sets_by_id.get(set_id)
        if stimulus_set is None or stimulus_set.source_dir is None:
            continue
        _resolve_existing_relative_dir(project_root, stimulus_set.source_dir)


def _resolve_existing_relative_dir(project_root: Path, relative_path: str) -> Path:
    normalized = validate_project_relative_path(relative_path)
    try:
        resolved = resolve_project_relative_path(project_root, normalized)
    except ValueError as exc:
        raise ProjectBundleError(f"Project path escapes the project root: {normalized}") from exc
    if not resolved.is_dir():
        raise ProjectBundleError(f"Required project folder is missing: {normalized}")
    return resolved


def _resolve_existing_relative_file(project_root: Path, relative_path: str) -> Path:
    normalized = validate_project_relative_path(relative_path)
    try:
        resolved = resolve_project_relative_path(project_root, normalized)
    except ValueError as exc:
        raise ProjectBundleError(f"Project path escapes the project root: {normalized}") from exc
    if not resolved.is_file():
        raise ProjectBundleError(f"Required project file is missing: {normalized}")
    return resolved


def _collect_bundle_file_paths(project_root: Path) -> list[str]:
    project_file = project_json_path(project_root)
    stimuli_root = filesystem_path(stimuli_dir(project_root))
    if not stimuli_root.is_dir():
        raise ProjectBundleError("Project bundle export requires a stimuli folder.")

    project_root = filesystem_path(project_root)
    _reject_bundle_source_link(project_file, PROJECT_FILENAME)
    _reject_bundle_source_link(stimuli_root, STIMULI_DIRNAME)
    paths = [PROJECT_FILENAME]
    pending_directories = [stimuli_root]
    while pending_directories:
        directory = pending_directories.pop()
        for path in sorted(directory.iterdir(), key=lambda item: item.name.lower()):
            relative_path = path.relative_to(project_root).as_posix()
            _reject_bundle_source_link(path, relative_path)
            if path.is_dir():
                pending_directories.append(path)
            elif not is_finder_metadata_file(path):
                paths.append(_validate_archive_member_name(relative_path))
    _validate_portable_bundle_paths(paths)
    return sorted(set(paths), key=str.lower)


def _validate_portable_bundle_paths(
    paths: list[str] | set[str], *, directory_paths: set[str] | None = None,
) -> None:
    try:
        validate_portable_path_inventory(paths, directory_paths=directory_paths or ())
    except ValueError as error:
        raise ProjectBundleError(str(error)) from error


def _reject_bundle_source_link(path: Path, relative_path: str) -> None:
    metadata = path.lstat()
    if (
        stat.S_ISLNK(metadata.st_mode)
        or getattr(metadata, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise ProjectBundleError(
            f"Project bundle cannot include linked files or folders: {relative_path}. "
            "Copy the actual files into the project before exporting."
        )
    if not (stat.S_ISREG(metadata.st_mode) or stat.S_ISDIR(metadata.st_mode)):
        raise ProjectBundleError(f"Project bundle cannot include special files: {relative_path}")


def _bundle_references(
    project: ProjectFile, manifest: StimulusManifest,
) -> list[tuple[str, str | None]]:
    """Pair each source folder with its set ID, and each required file with None."""
    references: list[tuple[str, str | None]] = [
        (entry.source_dir, entry.set_id) for entry in project.stimulus_sets
        if entry.source_dir is not None
    ]
    references.extend((entry.source_dir, entry.set_id) for entry in manifest.sets)
    references.extend(
        (path, None) for entry in manifest.sets for asset in entry.assets
        for path in (
            asset.source.relative_path, *(item.relative_path for item in asset.derivatives),
        )
    )
    references.extend((path, None) for _owner, path in owned_image_references(
        project.task_modules, project.condition_modifiers,
    ))
    return references


def _bundle_export_paths(
    project: ProjectFile, manifest: StimulusManifest, paths: list[str],
) -> list[str]:
    """Keep authored spelling if a source filesystem presents decomposed Unicode.

    Only canonical Unicode equivalence is allowed here. Case is never repaired,
    source files are untouched, and references that disagree with each other fail.
    """

    spellings: dict[str, str] = {}
    try:
        for reference, _directory_set_id in _bundle_references(project, manifest):
            validate_portable_relative_path(reference)
            prefix = PurePosixPath()
            for part in PurePosixPath(reference).parts:
                prefix /= part
                spelling = prefix.as_posix()
                previous = spellings.setdefault(portable_path_spelling(spelling), spelling)
                if previous != spelling:
                    raise ProjectBundleError(
                        "Project references use inconsistent Unicode spelling: "
                        f"{previous!r}, {spelling!r}. Update the references to use one spelling."
                    )
    except ValueError as error:
        raise ProjectBundleError(str(error)) from error
    exported: list[str] = []
    for path in paths:
        original_prefix = PurePosixPath()
        exported_prefix = PurePosixPath()
        for part in PurePosixPath(path).parts:
            original_prefix /= part
            authored = spellings.get(portable_path_spelling(original_prefix.as_posix()))
            exported_prefix = PurePosixPath(authored) if authored else exported_prefix / part
        exported.append(exported_prefix.as_posix())
    _validate_portable_bundle_paths(exported)
    return sorted(exported, key=str.lower)


def _validate_bundle_references(
    project: ProjectFile, manifest: StimulusManifest, paths: list[str],
) -> set[str]:
    """Check exact archive spelling and return native-scene slots needing no files."""

    placeholders = masking_placeholder_set_ids(project, manifest)
    files = set(paths)
    _validate_font_references(project, files)
    directories = {
        parent.as_posix()
        for path in paths for parent in PurePosixPath(path).parents if parent.parts
    }
    aliases = {portable_path_key(path): path for path in files | directories}
    try:
        for path, directory_set_id in _bundle_references(project, manifest):
            validate_portable_relative_path(path)
            is_directory = directory_set_id is not None
            if path in (directories if is_directory else files):
                continue
            alias = aliases.get(portable_path_key(path))
            if alias is not None:
                difference = (
                    "Unicode spelling"
                    if portable_path_spelling(path) == portable_path_spelling(alias)
                    else "capitalization"
                )
                raise ProjectBundleError(
                    f"Project reference {difference} does not match its payload: {path!r}; "
                    f"stored as {alias!r}. Update the project reference to match before exporting."
                )
            if directory_set_id in placeholders:
                continue
            kind = "folder" if is_directory else "file"
            raise ProjectBundleError(f"Required project {kind} is missing from bundle: {path}")
    except ValueError as error:
        raise ProjectBundleError(str(error)) from error
    return placeholders


def _write_bundle_archive(
    project_root: Path,
    bundle_path: Path,
    bundle_manifest: ProjectBundleManifest,
    *,
    relative_paths: list[str],
    payload_overrides: dict[str, bytes],
    cancel_event: Event | None = None,
    library_safe: bool = False,
    locked_snapshot: tuple[str, StimulusManifest] | None = None,
) -> ProjectBundleManifest:
    """Record hashes from the same bounded reads that supply archive payload bytes."""

    if len(relative_paths) > MAX_BUNDLE_PAYLOAD_FILES:
        raise ProjectBundleError(
            "Project bundle contains too many payload files "
            f"({len(relative_paths):,}; limit {MAX_BUNDLE_PAYLOAD_FILES:,})."
        )
    bundle_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = bundle_path.with_name(f".{bundle_path.name}.{uuid.uuid4().hex}.tmp")
    created = False
    try:
        with zipfile.ZipFile(temp_path, mode="x", compression=zipfile.ZIP_DEFLATED) as archive:
            created = True
            records: list[ProjectBundleFileRecord] = []
            total_size = 0
            for relative_path in relative_paths:
                _check_cancelled(cancel_event)
                payload_override = payload_overrides.get(relative_path)
                if payload_override is None:
                    source_path = _resolve_existing_relative_file(project_root, relative_path)
                    info = zipfile.ZipInfo.from_file(source_path, arcname=relative_path)
                else:
                    info = zipfile.ZipInfo(relative_path)
                    info.file_size = len(payload_override)
                _validate_payload_size(relative_path, info.file_size, total_size + info.file_size)
                info.compress_type = zipfile.ZIP_DEFLATED
                digest, size = hashlib.sha256(), 0
                source_handle = (
                    source_path.open("rb") if payload_override is None
                    else io.BytesIO(payload_override)
                )
                with source_handle as source, archive.open(info, "w", force_zip64=True) as target:
                    for chunk in iter(lambda: source.read(65536), b""):
                        _check_cancelled(cancel_event)
                        size += len(chunk)
                        _validate_payload_size(relative_path, size, total_size + size)
                        target.write(chunk)
                        digest.update(chunk)
                total_size += size
                records.append(ProjectBundleFileRecord(
                    path=relative_path, size_bytes=size, sha256=digest.hexdigest(),
                ))
            bundle_manifest = bundle_manifest.model_copy(update={"files": records})
            _validate_bundle_manifest_resource_limits(bundle_manifest)
            manifest_payload = bundle_manifest.model_dump_json(
                indent=2, exclude_none=True,
            ).encode("utf-8")
            if len(manifest_payload) > MAX_BUNDLE_MANIFEST_BYTES:
                raise ProjectBundleError(
                    "Project bundle file exceeds the "
                    f"{MAX_BUNDLE_MANIFEST_BYTES:,}-byte limit: {BUNDLE_MANIFEST_FILENAME}"
                )
            archive.writestr(BUNDLE_MANIFEST_FILENAME, manifest_payload)
        with zipfile.ZipFile(temp_path, mode="r") as archive:
            _validate_archive_member_count(archive)
            written_manifest = _read_bundle_manifest_from_archive(archive)
            _validate_bundle_resource_limits(archive, written_manifest)
            if library_safe:
                _validate_library_archive(archive, written_manifest, cancel_event=cancel_event)
        if locked_snapshot is not None:
            _verify_approved_bundle_media(project_root, *locked_snapshot, records)
        _check_cancelled(cancel_event)
        replace_file_atomically(temp_path, bundle_path)
        return bundle_manifest
    except Exception:
        if created:
            temp_path.unlink(missing_ok=True)
        raise


def _verify_approved_bundle_media(
    root: Path, version_id: str, source_manifest: StimulusManifest,
    records: list[ProjectBundleFileRecord],
) -> None:
    # These are digests of the actual ZIP payload, including data read while export ran.
    def exports_media(path: str) -> bool:
        return (
            path.startswith(f"{STIMULI_DIRNAME}/")
            and path != f"{STIMULI_DIRNAME}/{MANIFEST_FILENAME}"
            and path not in FONT_DIGESTS
            and not is_finder_metadata_file(filesystem_path(root / path))
        )

    expected = {
        portable_path_spelling(path): digest
        for path, digest in accepted_stimulus_digests(root).items()
        if exports_media(path)
    }
    written = {
        portable_path_spelling(record.path): record.sha256 for record in records
        if exports_media(record.path)
    }
    try:
        lock = require_locked_setup_ready(root, version_id=version_id)
    except SetupLockError as exc:
        raise ProjectBundleError(str(exc)) from exc
    if lock is None or expected != written or _load_manifest_for_bundle(root) != source_manifest:
        raise ProjectBundleError(
            "Setup media changed during export. Review the locked setup before exporting again."
        )


def _unique_import_project_dir(parent_dir: Path, source_project_id: str) -> tuple[Path, str]:
    candidate_id = source_project_id
    candidate_dir = project_dir(parent_dir, candidate_id)
    if not filesystem_path(candidate_dir).exists():
        return candidate_dir, candidate_id

    base_id = f"{source_project_id}-from-bundle"
    candidate_id = base_id
    candidate_dir = project_dir(parent_dir, candidate_id)
    suffix = 2
    while filesystem_path(candidate_dir).exists():
        candidate_id = f"{base_id}-{suffix}"
        candidate_dir = project_dir(parent_dir, candidate_id)
        suffix += 1
    return candidate_dir, candidate_id


def _rewrite_imported_project_id(
    staged_project_root: Path,
    *,
    project: ProjectFile,
    manifest: StimulusManifest,
    project_id: str,
) -> tuple[ProjectFile, StimulusManifest]:
    meta = project.meta.model_copy(update={"project_id": project_id})
    updated_project = project.model_copy(update={"meta": meta})
    updated_manifest = manifest.model_copy(update={"project_id": project_id})
    save_project_file(updated_project, project_json_path(staged_project_root))
    write_stimulus_manifest(staged_project_root, updated_manifest)
    return updated_project, updated_manifest


def _ensure_import_project_structure(project_root: Path) -> None:
    for folder in (
        stimuli_dir(project_root),
        stimulus_original_images_root(project_root),
        stimulus_generated_variants_root(project_root),
        task_assets_root(project_root),
        runs_dir(project_root),
        cache_dir(project_root),
        logs_dir(project_root),
    ):
        folder.mkdir(parents=True, exist_ok=True)
