"""Source-image import and derived-asset materialization pipeline. It copies supported
inputs into the project, updates manifest-backed asset records, and generates
deterministic preprocessing variants for compilation to consume. This module owns
preprocessing I/O and provenance, not ProjectFile editing semantics, RunSpec
construction, or runtime launch behavior."""

from __future__ import annotations

import errno
import os
import shutil
import tempfile
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from PIL import Image

from fpvs_studio.core.enums import StimulusModality, StimulusVariant
from fpvs_studio.core.file_hash import file_sha256
from fpvs_studio.core.models import ProjectFile, StimulusSet
from fpvs_studio.core.paths import (
    filesystem_path,
    resolve_project_relative_path,
    stimulus_manifest_path,
    stimulus_originals_dir,
    stimulus_variant_dirname,
    to_project_relative_posix,
)
from fpvs_studio.core.portable_paths import portable_path_key, validate_portable_path_inventory
from fpvs_studio.core.study_versions import ensure_working_setup, stage_saved_stimulus
from fpvs_studio.preprocessing.controls import (
    generate_phase_scrambled_png,
    generate_rot180_png,
)
from fpvs_studio.preprocessing.grayscale import generate_grayscale_png
from fpvs_studio.preprocessing.inspection import (
    SUPPORTED_SOURCE_SUFFIXES,
    ImageInspectionError,
    inspect_source_directory,
    summary_to_stimulus_set,
)
from fpvs_studio.preprocessing.manifest import (
    create_empty_manifest,
    find_manifest_set,
    inspection_summary_to_manifest_set,
    read_stimulus_manifest,
    upsert_asset_derivative,
    upsert_manifest_set,
    write_stimulus_manifest,
)
from fpvs_studio.preprocessing.models import (
    DerivedImageRecord,
    StimulusAssetRecord,
    StimulusManifest,
    StimulusSetInspectionSummary,
    StimulusSetManifest,
)
from fpvs_studio.preprocessing.source_files import generated_png_name, source_image_directory_files

PHASE_SCRAMBLE_POLICY = "fft-amplitude-preserved-noise-phase-v1"


def import_fresh_stimulus_source_directory(
    *,
    source_dir: Path,
    project_root: Path,
    set_id_prefix: str,
    set_name: str,
    strict: bool = True,
) -> tuple[StimulusSetInspectionSummary, StimulusSet]:
    """Import a new independent pool without changing any existing stimulus set."""

    return import_stimulus_source_directory(
        source_dir=source_dir,
        project_root=project_root,
        set_id=f"{set_id_prefix}-{uuid4().hex[:12]}",
        set_name=set_name,
        strict=strict,
    )


def import_stimulus_source_directory(
    *,
    source_dir: Path,
    project_root: Path,
    set_id: str,
    set_name: str,
    strict: bool = True,
) -> tuple[StimulusSetInspectionSummary, StimulusSet]:
    """Validate staged source copies and publish them as one new stimulus set."""

    source_dir = filesystem_path(source_dir)
    project_root = filesystem_path(project_root)
    destination_dir = stimulus_originals_dir(project_root, set_id)
    relative_prefix = to_project_relative_posix(project_root, destination_dir)
    destination_dir = filesystem_path(
        resolve_project_relative_path(project_root, relative_prefix)
    )
    if destination_dir.exists():
        raise FileExistsError(f"Stimulus source destination already exists: {destination_dir}")
    if not source_dir.is_dir():
        raise ImageInspectionError(f"Source directory does not exist: {source_dir}")
    source_files = source_image_directory_files(source_dir)
    try:
        validate_portable_path_inventory(
            item.name for item in source_files if item.suffix.lower() in SUPPORTED_SOURCE_SUFFIXES
        )
    except ValueError as error:
        raise ImageInspectionError(str(error)) from error
    unsupported = [
        item.name for item in source_files if item.suffix.lower() not in SUPPORTED_SOURCE_SUFFIXES
    ]
    if strict and unsupported:
        raise ImageInspectionError(
            "Unsupported source image files found: " + ", ".join(sorted(unsupported))
        )

    destination_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".import-", dir=destination_dir.parent) as temporary:
        staging = filesystem_path(Path(temporary))
        formats = ("JPEG", "PNG") if strict else ("JPEG", "PNG", "BMP", "TIFF")
        for item in source_files:
            if item.suffix.lower() in SUPPORTED_SOURCE_SUFFIXES:
                copied = staging / item.name
                shutil.copy2(item, copied)
                with Image.open(copied, formats=formats) as image:
                    image.load()
        summary = inspect_source_directory(
            staging,
            relative_prefix=relative_prefix,
            strict=strict,
        ).model_copy(update={"unsupported_files": sorted(unsupported)})
        stimulus_set = summary_to_stimulus_set(set_id=set_id, name=set_name, summary=summary)
        staging.rename(destination_dir)

    return summary, stimulus_set


def materialize_project_assets(
    project: ProjectFile,
    *,
    project_root: Path,
    manifest: StimulusManifest | None = None,
    variants: list[StimulusVariant] | None = None,
) -> StimulusManifest:
    """Inspect imported sources, generate deterministic derivatives, and persist the manifest."""

    project_root = filesystem_path(project_root)
    requested_variants = variants or list(project.settings.supported_variants)
    existing_manifest = manifest or _load_or_create_manifest(project, project_root)
    working_manifest = existing_manifest
    used_paths = {
        portable_path_key(record.relative_path)
        for previous_set in existing_manifest.sets
        for asset in previous_set.assets
        for record in asset.derivatives
    }

    for stimulus_set in project.stimulus_sets:
        if stimulus_set.modality != StimulusModality.IMAGE:
            continue
        if stimulus_set.source_dir is None:
            raise ValueError(f"Image stimulus set '{stimulus_set.name}' is missing source_dir.")
        source_dir = project_root / Path(stimulus_set.source_dir)
        inspection_summary = inspect_source_directory(
            source_dir,
            relative_prefix=stimulus_set.source_dir,
            strict=True,
        )
        inspected_manifest_set = inspection_summary_to_manifest_set(
            set_id=stimulus_set.set_id,
            summary=inspection_summary,
        )
        previous_manifest_set = find_manifest_set(
            existing_manifest,
            set_id=stimulus_set.set_id,
        )
        manifest_set = _merge_existing_derivatives(
            inspected_manifest_set,
            previous_manifest_set=previous_manifest_set,
        )
        manifest_set = _materialize_manifest_set_variants(
            manifest_set,
            project_root=project_root,
            variants=requested_variants,
            used_paths=used_paths,
        )
        working_manifest = upsert_manifest_set(working_manifest, manifest_set)

    ensure_working_setup(project_root)
    if (
        manifest is not None
        or working_manifest != existing_manifest
        or not stimulus_manifest_path(project_root).is_file()
    ):
        write_stimulus_manifest(project_root, working_manifest)
    return working_manifest


def _load_or_create_manifest(project: ProjectFile, project_root: Path) -> StimulusManifest:
    """Load the current manifest or create an empty one for the project."""

    manifest_path = stimulus_manifest_path(project_root)
    if manifest_path.is_file():
        return read_stimulus_manifest(project_root)
    return create_empty_manifest(project.meta.project_id)


def _merge_existing_derivatives(
    manifest_set: StimulusSetManifest,
    *,
    previous_manifest_set: StimulusSetManifest | None,
) -> StimulusSetManifest:
    """Carry forward derivative metadata for unchanged source files."""

    if previous_manifest_set is None:
        return manifest_set

    previous_assets = {
        asset.source.relative_path: asset
        for asset in previous_manifest_set.assets
        if asset.source.sha256
    }
    merged_assets: list[StimulusAssetRecord] = []

    for asset in manifest_set.assets:
        previous_asset = previous_assets.get(asset.source.relative_path)
        if previous_asset is not None and previous_asset.source.sha256 == asset.source.sha256:
            source = asset.source.model_copy(
                update={"imported_at": previous_asset.source.imported_at}
            )
            merged_assets.append(
                asset.model_copy(
                    update={"source": source, "derivatives": previous_asset.derivatives}
                )
            )
        else:
            merged_assets.append(asset)

    available_variants = {
        StimulusVariant.ORIGINAL,
        *(derivative.variant for asset in merged_assets for derivative in asset.derivatives),
    }
    return manifest_set.model_copy(
        update={
            "assets": merged_assets,
            "available_variants": _sorted_variants(list(available_variants)),
        }
    )


def _materialize_manifest_set_variants(
    manifest_set: StimulusSetManifest,
    *,
    project_root: Path,
    variants: list[StimulusVariant],
    used_paths: set[str],
) -> StimulusSetManifest:
    """Ensure the requested variants exist on disk and in the manifest."""

    available_variants = set(manifest_set.available_variants)
    materialized_assets: list[StimulusAssetRecord] = []

    for asset in manifest_set.assets:
        materialized_asset = asset
        for variant in variants:
            if variant == StimulusVariant.ORIGINAL:
                available_variants.add(variant)
                continue
            derivative = _ensure_derivative(
                asset=materialized_asset,
                set_id=manifest_set.set_id,
                project_root=project_root,
                variant=variant,
                used_paths=used_paths,
            )
            materialized_asset = upsert_asset_derivative(materialized_asset, derivative)
            available_variants.add(variant)
        materialized_assets.append(materialized_asset)

    return manifest_set.model_copy(
        update={
            "assets": materialized_assets,
            "available_variants": _sorted_variants(list(available_variants)),
        }
    )


def _ensure_derivative(
    *,
    asset: StimulusAssetRecord,
    set_id: str,
    project_root: Path,
    variant: StimulusVariant,
    used_paths: set[str],
) -> DerivedImageRecord:
    """Create one deterministic derivative when needed and return its manifest record."""

    existing_derivative = next(
        (item for item in asset.derivatives if item.variant == variant),
        None,
    )
    prefix = f"stimuli/generated-variants/{set_id}/{stimulus_variant_dirname(variant.value)}/"
    source_name = Path(asset.source.relative_path)
    if existing_derivative is None:
        filename = generated_png_name(source_name, asset.source.sha256, used_paths, prefix=prefix)
    else:
        filename = f"{source_name.stem}-{asset.source.sha256[:12]}.png"
    relative_path = prefix + filename
    destination_path = project_root / Path(relative_path)

    if existing_derivative is not None:
        imported_layout = existing_derivative.relative_path != relative_path
        recorded_path = (
            resolve_project_relative_path(project_root, existing_derivative.relative_path)
            if imported_layout else destination_path
        )
        if recorded_path.is_file():
            digest = file_sha256(recorded_path)
            if (
                existing_derivative.sha256 is not None
                and existing_derivative.sha256.lower() != digest
            ):
                raise ValueError(f"Stimulus checksum differs from the manifest: {recorded_path}")
            return existing_derivative.model_copy(update={
                "resolution": asset.source.resolution,
                "sha256": existing_derivative.sha256 or digest,
            })
        if imported_layout and not existing_derivative.sha256 and destination_path.is_file():
            return existing_derivative.model_copy(update={
                "relative_path": relative_path,
                "resolution": asset.source.resolution,
                "sha256": file_sha256(destination_path),
            })

    source_path = project_root / Path(asset.source.relative_path)
    seed: int | None = _variant_seed(asset.source.sha256, variant=variant)
    if existing_derivative is not None and existing_derivative.sha256:
        _restore_recorded_png(
            project_root, existing_derivative, destination_path, source_path, seed
        )
        return existing_derivative

    conversion = _generate_variant(variant, source_path, destination_path, seed)
    if variant == StimulusVariant.PHASE_SCRAMBLED:
        parameters = {"policy": PHASE_SCRAMBLE_POLICY}
        deterministic_policy = PHASE_SCRAMBLE_POLICY
    else:
        parameters = {}
        deterministic_policy = "deterministic-transform-v1"
        seed = None

    if conversion:
        parameters["source_conversion"] = conversion

    return DerivedImageRecord(
        variant=variant,
        relative_path=relative_path,
        resolution=asset.source.resolution,
        sha256=file_sha256(destination_path),
        parameters=parameters,
        seed=seed,
        deterministic_policy=deterministic_policy,
    )


def _restore_recorded_png(
    project_root: Path, record: DerivedImageRecord, canonical: Path, source: Path, seed: int | None,
) -> None:
    """Publish a missing recorded derivative only after checking its exact staged bytes."""

    target = filesystem_path(resolve_project_relative_path(project_root, record.relative_path))
    if (
        not target.is_relative_to(project_root.resolve() / "stimuli")
        or target.suffix.lower() != ".png"
    ):
        raise ValueError(f"Cannot restore this project stimulus PNG: {record.relative_path}")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".variant-repair-", dir=target.parent) as stage:
        candidate = Path(stage) / "candidate.png"
        assert record.sha256 is not None
        expected = record.sha256.lower()
        if not stage_saved_stimulus(project_root, record.relative_path, expected, candidate):
            if canonical.is_file():
                shutil.copyfile(canonical, candidate)
            else:
                conversion = _generate_variant(record.variant, source, candidate, seed)
                if (conversion and "source_conversion" not in record.parameters
                        and file_sha256(candidate) != expected):
                    # Only retry a missing, historically clipped 16-bit derivative.
                    # Neither attempt can be published without the recorded hash.
                    _generate_variant(record.variant, source, candidate, seed, legacy_gray16=True)
            if file_sha256(candidate) != expected:
                raise ValueError(
                    "Stimulus checksum differs from the manifest. Restore the original PNG "
                    f"from a project backup: {record.relative_path}"
                )
        if os.name == "nt":
            candidate.rename(target)  # On Windows rename fails if the destination exists.
        else:
            try:
                os.link(candidate, target)
            except OSError as error:
                if error.errno not in {errno.ENOTSUP, errno.ENOSYS, errno.EPERM}:
                    raise
                # Removable volumes can lack hard links. Create exclusively there as well.
                with candidate.open("rb") as staged:
                    output = target.open("xb")
                    try:
                        with output:
                            shutil.copyfileobj(staged, output)
                    except BaseException:
                        target.unlink()
                        raise


def _generate_variant(
    variant: StimulusVariant, source: Path, destination: Path, seed: int | None,
    *, legacy_gray16: bool = False,
) -> str | None:
    generator = _variant_generator(variant)
    options = {"legacy_gray16": True} if legacy_gray16 else {}
    if variant == StimulusVariant.PHASE_SCRAMBLED:
        return generator(source, destination, seed=seed, **options)
    return generator(source, destination, **options)


def _variant_generator(variant: StimulusVariant) -> Callable[..., str | None]:
    """Return the generator callable for a derived variant."""

    if variant == StimulusVariant.GRAYSCALE:
        return generate_grayscale_png
    if variant == StimulusVariant.ROT180:
        return generate_rot180_png
    if variant == StimulusVariant.PHASE_SCRAMBLED:
        return generate_phase_scrambled_png
    raise ValueError(f"Unsupported derived variant '{variant.value}'.")


def _variant_seed(source_sha256: str, *, variant: StimulusVariant) -> int:
    """Build a deterministic per-asset seed for randomized preprocessing variants."""

    digest = sha256(f"{variant.value}:{source_sha256}".encode()).hexdigest()
    return int(digest[:16], 16)


def _sorted_variants(variants: list[StimulusVariant]) -> list[StimulusVariant]:
    """Return variants in stable enum-value order without duplicates."""

    return sorted(set(variants), key=lambda item: item.value)
