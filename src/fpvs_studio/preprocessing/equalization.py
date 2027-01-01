"""Standalone, deterministic matching of grayscale image intensity and RMS contrast."""

from __future__ import annotations

import io
import json
import math
import os
from collections.abc import Callable, Iterable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path
from queue import SimpleQueue
from threading import Event, Lock
from typing import TypeVar

import numpy as np
from PIL import Image, ImageFile, ImageOps
from PIL import __version__ as pillow_version
from PIL.TiffImagePlugin import TiffImageFile

from fpvs_studio import __version__ as studio_version
from fpvs_studio.core.file_hash import file_sha256
from fpvs_studio.core.paths import filesystem_path
from fpvs_studio.core.serialization import read_file_prefix
from fpvs_studio.preprocessing.inspection import (
    MAX_BUNDLE_IMAGE_BYTES,
    MAX_IMAGE_DIMENSION,
    MAX_IMAGE_PIXELS,
    has_multiple_frames,
)
from fpvs_studio.preprocessing.normalization import NORMALIZATION_INPUT_SUFFIXES
from fpvs_studio.preprocessing.source_files import (
    is_created_output,
    output_identity,
    remove_created_output,
    source_file_test,
)

TARGET_MEAN = 128.0
REPORT_NAME = "image-equalizer-report.json"
QUANTIZATION_TOLERANCE = 0.501
# NumPy 2.2 accumulated the original equalizer's float64 variance in blocks of this size.
_VARIANCE_BLOCK_PIXELS = 8192
_PhaseResult = TypeVar("_PhaseResult")


class ImageEqualizationError(ValueError):
    """A batch cannot be completed without changing its scientific or file contract."""


class ImageEqualizationCancelled(ImageEqualizationError):
    """The caller cancelled processing; owned outputs have been removed."""


@dataclass(frozen=True)
class FolderPair:
    input_dir: Path
    output_dir: Path


@dataclass(frozen=True)
class ImageStatistics:
    mean: float
    standard_deviation: float
    minimum: float
    maximum: float

    @property
    def rms_contrast(self) -> float:
        return self.standard_deviation / self.mean if self.mean else 0.0


@dataclass(frozen=True)
class EqualizedImage:
    source: Path
    destination: Path
    source_sha256: str
    output_sha256: str
    before: ImageStatistics
    after: ImageStatistics


@dataclass(frozen=True)
class ImageEqualizationResult:
    images: tuple[EqualizedImage, ...]
    reports: tuple[Path, ...]
    target_standard_deviation: float
    requested_standard_deviation: float
    skipped_files: tuple[Path, ...]
    workers: int

    @property
    def contrast_reduced(self) -> bool:
        return self.target_standard_deviation < self.requested_standard_deviation - 1e-8


def _statistics(pixels: np.ndarray) -> ImageStatistics:
    samples = pixels.ravel()
    mean = float(samples.mean(dtype=np.float64))
    sum_squares = 0.0
    # Batch eight independent rows to cut Python dispatch between workers.
    # Keep the same 8192-pixel sums and add them in the original order.
    width = _VARIANCE_BLOCK_PIXELS
    scratch = np.empty(min(samples.size, 8 * width), dtype=np.float64)
    for start in range(0, samples.size, 8 * width):
        block = samples[start:start + scratch.size]
        deviations = scratch[:block.size]
        np.subtract(block, mean, dtype=np.float64, out=deviations)
        np.square(deviations, out=deviations)
        full = block.size // width * width
        if full:
            rows = deviations[:full].reshape(-1, width)
            for subtotal in rows.sum(axis=1):
                sum_squares += float(subtotal)
        if full < block.size:
            sum_squares += float(deviations[full:].sum())
    return ImageStatistics(
        mean,
        math.sqrt(sum_squares / samples.size),
        float(pixels.min()),
        float(pixels.max()),
    )


def _read_grayscale(path: Path) -> tuple[np.ndarray, str]:
    """Decode one bounded, opaque 8-bit image without monitor/profile assumptions."""
    try:
        if ImageFile.LOAD_TRUNCATED_IMAGES:
            raise ImageEqualizationError("Image Equalizer requires strict image decoding.")
        data = read_file_prefix(path, MAX_BUNDLE_IMAGE_BYTES + 1)
        if len(data) > MAX_BUNDLE_IMAGE_BYTES:
            raise ImageEqualizationError("Image exceeds the 64 MiB file limit.")
        with Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "BMP", "TIFF")) as image:
            width, height = image.size
            if (max(width, height) > MAX_IMAGE_DIMENSION
                    or width * height > MAX_IMAGE_PIXELS):
                raise ImageEqualizationError("Image exceeds the 8192-axis / 16-megapixel limit.")
            if has_multiple_frames(image):
                raise ImageEqualizationError("Use a single-frame image.")
            # Pillow can expose 16-bit RGB files as mode RGB after down-conversion.
            high_depth = image.format == "PNG" and data[24] > 8
            if isinstance(image, TiffImageFile):
                bits = image.tag_v2.get(258, (1,))
                high_depth = any(bit > 8 for bit in (bits if isinstance(bits, tuple) else (bits,)))
            if high_depth:
                raise ImageEqualizationError("Convert this image to 8-bit RGB or grayscale first.")
            if image.mode not in {"1", "L", "LA", "P", "RGB", "RGBA"}:
                raise ImageEqualizationError("Convert this image to 8-bit RGB or grayscale first.")
            image.verify()
        with Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "BMP", "TIFF")) as image:
            image.load()
            if "A" in image.getbands() or "transparency" in image.info:
                if image.convert("RGBA").getchannel("A").getextrema() != (255, 255):
                    raise ImageEqualizationError(
                        "Flatten transparency onto your experiment background first."
                    )
            ImageOps.exif_transpose(image, in_place=True)
            pixels = np.asarray(image if image.mode == "L" else image.convert("L"))
        return pixels, sha256(data).hexdigest()
    except (OSError, ValueError, Image.DecompressionBombError) as error:
        raise ImageEqualizationError(f"{path.name}: {error}") from error


def _equalized_png(
    source: Path, before: ImageStatistics, source_digest: str, target_std: float,
) -> bytes:
    """Encode the matched image so its working pixels are released before verification."""
    pixels, current_digest = _read_grayscale(source)
    if current_digest != source_digest:
        raise ImageEqualizationError(f"Source changed during processing: {source}")
    # Each grayscale code always gives the same result. Preserve the original
    # float32 rounding after each operation and check only the source range.
    table = np.arange(256, dtype=np.float32)
    levels = table[int(before.minimum):int(before.maximum) + 1]
    levels -= before.mean
    levels *= target_std / before.standard_deviation
    levels += TARGET_MEAN
    np.rint(levels, out=levels)
    if levels.min() < 0 or levels.max() > 255:
        raise ImageEqualizationError(f"Calculated intensity is out of range: {source}")
    with io.BytesIO() as buffer:
        Image.fromarray(pixels).point(table.astype(np.uint8).tolist()).save(buffer, format="PNG")
        return buffer.getvalue()


def _overlap(first: Path, second: Path) -> bool:
    return first == second or first in second.parents or second in first.parents


def _preflight(
    pairs: Iterable[FolderPair],
) -> tuple[tuple[FolderPair, ...], list[tuple[Path, Path]], tuple[Path, ...]]:
    resolved = tuple(FolderPair(
        filesystem_path(pair.input_dir).resolve(),
        filesystem_path(pair.output_dir).resolve(),
    ) for pair in pairs)
    if not resolved:
        raise ImageEqualizationError("Add at least one input/output folder pair.")
    inputs = [pair.input_dir for pair in resolved]
    outputs = [pair.output_dir for pair in resolved]
    if len(set(inputs)) != len(inputs):
        raise ImageEqualizationError("Each input folder may appear only once.")
    if any(_overlap(source, output) for source in inputs for output in outputs):
        raise ImageEqualizationError("Output folders must be separate from all input folders.")
    if any(_overlap(output, other) for index, output in enumerate(outputs)
           for other in outputs[index + 1:]):
        raise ImageEqualizationError("Output folders must be separate from each other.")
    jobs: list[tuple[Path, Path]] = []
    skipped: list[Path] = []
    for pair in resolved:
        if not pair.input_dir.is_dir():
            raise ImageEqualizationError(f"Input folder is missing: {pair.input_dir}")
        if pair.output_dir.exists() and (
            not pair.output_dir.is_dir() or any(pair.output_dir.iterdir())
        ):
            raise ImageEqualizationError(f"Choose a new or empty output folder: {pair.output_dir}")
        sources = []
        paths = sorted(pair.input_dir.iterdir(), key=lambda p: (p.name.casefold(), p.name))
        is_file = source_file_test(pair.input_dir, len(paths))
        for path in paths:
            if is_file(path) and path.suffix.lower() in NORMALIZATION_INPUT_SUFFIXES:
                sources.append(path)
            else:
                skipped.append(path)
        if not sources:
            raise ImageEqualizationError(f"No supported images in: {pair.input_dir}")
        names: set[str] = set()
        for source in sources:
            name = f"{source.stem}.png"
            if name.casefold() in names:
                raise ImageEqualizationError(
                    f"Duplicate output name '{name}' in {pair.input_dir}. Rename a source first."
                )
            names.add(name.casefold())
            jobs.append((source, pair.output_dir / name))
    return resolved, jobs, tuple(skipped)


def equalize_image_folders(
    pairs: Iterable[FolderPair],
    *,
    cancel_flag: Callable[[], bool] | None = None,
    progress: Callable[[str], None] | None = None,
    max_workers: int | None = None,
) -> ImageEqualizationResult:
    """Match every image to one batch target; never overwrite existing files.

    Input folders are nonrecursive. Images are analyzed before any outputs are
    written. Up to four threads decode/transform independently; only scalar stats
    survive the first pass. A failed/cancelled batch removes only files it created.
    Empty output directories may remain. Reports are written only after all PNGs
    have been decoded again and checked within 0.501 code levels of the targets.
    """
    if max_workers is not None and (type(max_workers) is not int or max_workers < 1):
        raise ImageEqualizationError("Worker count must be a positive integer.")
    selected, jobs, skipped = _preflight(pairs)
    workers = min(4, max_workers or os.cpu_count() or 1, len(jobs))
    stop = Event()
    created: list[tuple[Path, tuple[int, int], str]] = []
    unverified: list[tuple[Path, OSError]] = []
    created_lock = Lock()

    def check_cancel() -> None:
        if stop.is_set() or (cancel_flag is not None and cancel_flag()):
            raise ImageEqualizationCancelled("Equalization cancelled. No batch outputs retained.")

    def announce(message: str) -> None:
        if progress is not None:
            progress(message)
            check_cancel()

    def run_phase(operation: Callable[[int], _PhaseResult], label: str) -> list[_PhaseResult]:
        check_cancel()
        if workers == 1:
            serial = []
            for index in range(len(jobs)):
                serial.append(operation(index))
                check_cancel()
                announce(f"{label} {index + 1} of {len(jobs)} images…")
            return serial
        # Executor.map submits the entire folder up front and waits for the
        # first image even when another has failed. Keep one extra job per
        # worker ready and restore source order only after the phase succeeds.
        ready: SimpleQueue[Future[_PhaseResult]] = SimpleQueue()
        pending: dict[Future[_PhaseResult], int] = {}
        completed: dict[int, _PhaseResult] = {}
        submitted = 0
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="image-equalizer") as pool:
            try:
                while len(completed) < len(jobs):
                    check_cancel()
                    while submitted < len(jobs) and len(pending) < 2 * workers:
                        future = pool.submit(operation, submitted)
                        pending[future] = submitted
                        future.add_done_callback(ready.put)
                        submitted += 1
                    future = ready.get()
                    completed[pending.pop(future)] = future.result()
                    check_cancel()
                    announce(f"{label} {len(completed)} of {len(jobs)} images…")
            except Exception:
                stop.set()
                raise
        return [completed[i] for i in range(len(jobs))]

    def analyze(index: int) -> tuple[ImageStatistics, str]:
        check_cancel()
        source, _ = jobs[index]
        pixels, digest = _read_grayscale(source)
        stats = _statistics(pixels)
        if stats.standard_deviation == 0:
            raise ImageEqualizationError(
                f"{source.name}: Flat images cannot be contrast-matched. Remove this image."
            )
        return stats, digest

    def write_new(path: Path, data: bytes) -> str:
        check_cancel()
        expected = sha256(data).hexdigest()
        stream = path.open("xb")
        identity = None
        try:
            with stream as output:
                identity = output_identity(output)
                output.write(data)
        except OSError as error:
            if identity is None:
                # Other workers can fail before the coordinator sees this error.
                with created_lock:
                    unverified.append((path, error))
            else:
                # Clean up a short write only if it still matches our prefix.
                try:
                    size = path.lstat().st_size
                except FileNotFoundError:
                    pass
                except OSError as failure:
                    with created_lock:
                        unverified.append((path, failure))
                else:
                    prefix = sha256(memoryview(data)[:size]).hexdigest()
                    with created_lock:
                        created.append((path, identity, prefix))
            raise
        with created_lock:
            created.append((path, identity, expected))
        return expected

    def unchanged(path: Path, identity: tuple[int, int], digest: str) -> bool:
        # A later in-place edit can preserve both the file ID and modification time.
        try:
            return is_created_output(path, identity) and file_sha256(path) == digest
        except FileNotFoundError:
            return False

    announce(f"Analyzing {len(jobs)} images…")
    measurements = run_phase(analyze, "Analyzed")

    requested_std = float(np.median([stats.standard_deviation for stats, _ in measurements]))
    feasible_limits = [min(
        TARGET_MEAN * stats.standard_deviation / (stats.mean - stats.minimum),
        (255.0 - TARGET_MEAN) * stats.standard_deviation / (stats.maximum - stats.mean),
    ) for stats, _ in measurements]
    target_std = min(requested_std, *feasible_limits)

    def transform(index: int) -> EqualizedImage:
        check_cancel()
        source, destination = jobs[index]
        before, digest = measurements[index]
        expected = write_new(destination, _equalized_png(source, before, digest, target_std))
        saved_pixels, output_digest = _read_grayscale(destination)
        if output_digest != expected:
            raise ImageEqualizationError(f"Equalized output changed while reading: {destination}")
        after = _statistics(saved_pixels)
        if (abs(after.mean - TARGET_MEAN) > QUANTIZATION_TOLERANCE
                or abs(after.standard_deviation - target_std) > QUANTIZATION_TOLERANCE
                or after.standard_deviation == 0):
            raise ImageEqualizationError(
                f"{source.name}: 8-bit output cannot meet the matching target. "
                "Review images with very low contrast or isolated extreme pixels."
            )
        return EqualizedImage(source, destination, digest, output_digest, before, after)

    try:
        check_cancel()
        for pair in selected:
            pair.output_dir.mkdir(parents=True, exist_ok=True)
            if any(pair.output_dir.iterdir()):
                raise ImageEqualizationError(f"Output folder is no longer empty: {pair.output_dir}")
        completed = run_phase(transform, "Equalized")
        reports = tuple(pair.output_dir / REPORT_NAME for pair in selected)
        result = ImageEqualizationResult(
            tuple(completed), reports, target_std, requested_std, skipped, workers,
        )
        report = {
            "algorithm": "studio-grayscale-mean-rms-v1",
            "software": {"studio": studio_version, "pillow": pillow_version,
                         "numpy": np.__version__},
            "grayscale": "Pillow L: 0.299 R + 0.587 G + 0.114 B, rounded to 8-bit",
            "domain": "stored code values; no ICC transform, gamma correction or photometry",
            "region": "whole image, after EXIF orientation; no cropping or resizing",
            "target_mean": TARGET_MEAN,
            "target_standard_deviation": target_std,
            "target_rms_contrast": target_std / TARGET_MEAN,
            "rms_definition": "population standard deviation / mean",
            "quantization_tolerance_code_levels": QUANTIZATION_TOLERANCE,
            "requested_standard_deviation": requested_std,
            "contrast_reduced_to_avoid_clipping": result.contrast_reduced,
            "limiting_sources": [str(jobs[i][0]) for i, limit in enumerate(feasible_limits)
                                 if abs(limit - target_std) < 1e-8],
            "folder_pairs": [asdict(pair) for pair in selected],
            "skipped_entries": skipped,
            "workers": workers,
            # Results are frozen. Serialize their fields without deep-copying
            # every source path, destination and pair of statistics.
            "images": [
                dict(vars(item), before=vars(item.before), after=vars(item.after),
                     output_rms_contrast=item.after.rms_contrast)
                for item in completed
            ],
        }
        data = (json.dumps(report, indent=2, default=str) + "\n").encode("utf-8")
        for path in reports:
            write_new(path, data)
        check_cancel()
        for path, identity, expected in created:
            if not unchanged(path, identity, expected):
                raise ImageEqualizationError(f"Equalized output was removed or changed: {path}")
            check_cancel()
        return result
    except Exception as error:
        cleanup_errors = [str(path) for path, failure in unverified if failure is not error]
        for path, identity, expected in reversed(created):
            try:
                if unchanged(path, identity, expected):
                    remove_created_output(path, identity)
            except OSError:
                cleanup_errors.append(str(path))
        if cleanup_errors:
            raise ImageEqualizationError(
                f"{error}\nCould not remove incomplete outputs: " + ", ".join(cleanup_errors)
            ) from error
        raise
