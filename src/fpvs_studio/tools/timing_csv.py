"""Read synchronized per-sample exports from any recorder without resampling."""

from __future__ import annotations

import csv
from math import isfinite
from pathlib import Path

from fpvs_studio.tools.biosemi_status import SignalCapture, StatusEvents, TransitionReader


def is_sample_csv(path: Path) -> bool:
    """A genuine BDF remains a BDF even if renamed to a CSV extension."""
    with path.open("rb") as stream:
        header = stream.readline(512)
    if header.startswith(b"\xffBIOSEMI"):
        return False
    return path.suffix.casefold() == ".csv" or b"sample" in header.lower()


def _word(raw: str) -> int:
    return int(raw, 16 if raw.strip().lower().startswith("0x") else 10)


def read_samples(
    path: Path,
    *,
    start_sample: int = 0,
    stop_sample: int | None = None,
    code_mask: int = 0xFF,
    detector_mask: int = 0x0400,
    active_low: bool = True,
    detector_threshold: float | None = None,
    capture: SignalCapture | None = None,
) -> tuple[StatusEvents, str]:
    """Validate the entire recording, retaining transitions only in [start, stop).

    Light is an already decoded 0/1 signal. Analog detector values use the
    operator's calibrated threshold in the source units. Status is an unsigned
    packed word with an independent detector bit and marker field.
    """
    reader = TransitionReader(start_sample)
    rate = 0.0
    count = 0
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.reader(stream, strict=True)
        header = [name.strip().casefold() for name in next(rows, [])]
        schema = {
            frozenset(("sample", "hz", "code", "light")): "csv_logical",
            frozenset(("sample", "hz", "code", "detector")): "csv_analog",
            frozenset(("sample", "hz", "status")): "csv_status",
        }.get(frozenset(header))
        if schema is None or len(header) != len(set(header)):
            raise ValueError(
                "Use a sample CSV with sample,hz,code,light or sample,hz,code,detector "
                "or sample,hz,status. Supply one row for every saved sample."
            )
        if schema == "csv_analog":
            if capture is None and (detector_threshold is None or not isfinite(detector_threshold)):
                raise ValueError(
                    "Analog detector CSV needs a finite calibrated detector threshold."
                )
        elif detector_threshold is not None:
            raise ValueError("Use a detector threshold only for an analog detector CSV.")
        if schema == "csv_status":
            if (
                not 0 < code_mask <= 0xFFFFFFFF
                or not 0 < detector_mask <= 0xFFFFFFFF
                or code_mask & detector_mask
                or detector_mask.bit_count() != 1
            ):
                raise ValueError("Use disjoint 32-bit masks with exactly one detector input bit.")
        elif code_mask != 0xFF or detector_mask != 0x0400:
            raise ValueError("Use masks only with a packed Status channel, not decoded CSV codes.")
        sample_col, hz_col = header.index("sample"), header.index("hz")
        packed = schema == "csv_status"
        code_col = header.index("status" if packed else "code")
        light_col = (
            header.index("light" if schema == "csv_logical" else "detector") if not packed else 0
        )
        for row in rows:
            if len(row) != len(header):
                raise ValueError(f"Wrong number of CSV fields at line {rows.line_num}.")
            try:
                sample = int(row[sample_col])
                hz = float(row[hz_col])
                value = _word(row[code_col])
                if packed:
                    if not 0 <= value <= 0xFFFFFFFF:
                        raise ValueError("Expected an unsigned 32-bit status word.")
                    code = value & code_mask
                    light = bool(value & detector_mask) != active_low
                    detector = float(value)
                else:
                    code = value
                    if not 0 <= code <= 255:
                        raise ValueError("Set code to 0 for idle or the received code from 1–255.")
                    detector = float(row[light_col])
                    if schema == "csv_logical":
                        if detector not in (0, 1):
                            raise ValueError("Logical light must be 0 for dark or 1 for bright.")
                        light = bool(detector)
                    else:
                        if not isfinite(detector):
                            raise ValueError("A detector sample must be finite.")
                        light = detector_threshold is not None and (
                            detector <= detector_threshold
                            if active_low
                            else detector >= detector_threshold
                        )
            except ValueError as exc:
                raise ValueError(f"Invalid sample CSV line {rows.line_num}. {exc}") from exc
            if sample != count:
                raise ValueError(
                    f"Sample discontinuity at CSV line {rows.line_num}. "
                    f"Expected {count} in contiguous zero-based data."
                )
            if not isfinite(hz) or hz <= 0 or (count and hz != rate):
                raise ValueError(
                    f"Require one fixed positive saved rate in Hz. Check line {rows.line_num}."
                )
            rate = hz
            if start_sample <= sample and (stop_sample is None or sample < stop_sample):
                if capture is None:
                    reader.append(sample, code, light)
                else:
                    capture.add(detector)
                    if capture.keep_codes:
                        reader.append(sample, code, False)
            count += 1
    stop = count if stop_sample is None else stop_sample
    if not 0 <= start_sample < stop <= count or stop - start_sample < 2:
        raise ValueError(f"Select at least two recorded CSV samples within [0, {count}).")
    return reader.finish(rate, count, stop, captured=capture is not None), schema
