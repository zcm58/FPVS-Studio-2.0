"""Shared support values for compiling project models into execution contracts."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone

SUPPORTED_SOURCE_SUFFIXES = (".jpg", ".jpeg", ".png")
SUPPORTED_DERIVED_SUFFIXES = (".png",)
RANDOM_SEED_UPPER_BOUND = 2**31
_CANCEL_CHECK: ContextVar[Callable[[], None] | None] = ContextVar(
    "compilation_cancel_check", default=None,
)


@dataclass
class _CompilationWork:
    maximum: int
    used: int = 0


_COMPILATION_WORK: ContextVar[_CompilationWork | None] = ContextVar(
    "compilation_work", default=None,
)


class CompileError(ValueError):
    """Raised when editable project state cannot be compiled into a run spec."""


@contextmanager
def compilation_cancellation(
    check: Callable[[], None] | None, *, max_work_units: int | None = None,
) -> Iterator[None]:
    """Keep cancellation and optional search work local to this invocation and thread."""
    token = _CANCEL_CHECK.set(check)
    work_token = _COMPILATION_WORK.set(
        _CompilationWork(max_work_units) if max_work_units is not None else None,
    )
    try:
        check_compilation_cancelled()
        yield
        check_compilation_cancelled()
    finally:
        _COMPILATION_WORK.reset(work_token)
        _CANCEL_CHECK.reset(token)


def check_compilation_cancelled(iteration: int = 0) -> None:
    """Check between operations and every 256 iterations of large compiler loops."""
    if iteration % 256 == 0:
        check = _CANCEL_CHECK.get()
        if check is not None:
            check()


def consume_compilation_work(units: int = 1) -> None:
    """Fail before untrusted search or repeated pool scans exceed their work budget."""
    work = _COMPILATION_WORK.get()
    if work is not None:
        work.used += units
        if work.used > work.maximum:
            raise CompileError(
                "Bundle compilation exceeds the schedule work limit "
                f"({work.maximum:,} units). Reduce repeated words or stimulus pool complexity."
            )


def make_run_id(condition_id: str, now: datetime | None = None) -> str:
    """Create a compact condition-run id."""

    timestamp = now or datetime.now(timezone.utc)
    return f"{condition_id}-{timestamp.strftime('%Y%m%dT%H%M%SZ')}"


def make_session_id(_project_id: str, random_seed: int) -> str:
    """Create a deterministic, path-friendly session identifier."""

    return f"session-{random_seed:010d}"


def make_session_run_id(
    *,
    global_order_index: int,
    condition_id: str,
) -> str:
    """Create a deterministic, path-friendly run id for one session entry."""

    return f"run-{global_order_index + 1:03d}-{condition_id}"


def display_background_color(value: str | tuple[int, int, int]) -> str:
    """Use full hex for RGB and shorthand colors in the presentation window."""

    if isinstance(value, tuple):
        return "#" + "".join(f"{channel:02X}" for channel in value)
    if value.startswith("#") and len(value) == 4:
        return "#" + "".join(channel * 2 for channel in value[1:])
    return value


def color_to_string(value: str | tuple[int, int, int]) -> str:
    """Resolve fixation colors once without depending on the engine's name table."""
    color = display_background_color(value)
    if color.startswith("#"):
        return color
    if color.casefold() in {"none", "transparent"}:
        return "transparent"
    from PIL import ImageColor

    try:
        return "#{:02X}{:02X}{:02X}".format(*ImageColor.getrgb(color))
    except ValueError as exc:
        raise ValueError(f"Unknown fixation color {value!r}. Use a web name or hex.") from exc


def validate_fixation_change(
    normal: str | tuple[int, int, int], changed: str | tuple[int, int, int],
) -> None:
    if color_to_string(normal).casefold() == color_to_string(changed).casefold():
        raise ValueError("Choose different default and change colors in Response.")


def namespaced_random_seed(random_seed: int, namespace: str) -> int:
    """Derive a stable independent seed without relying on process hash state."""

    payload = f"fpvs-studio:{random_seed}:{namespace}".encode()
    return int.from_bytes(hashlib.sha256(payload).digest()[:8], "big")
