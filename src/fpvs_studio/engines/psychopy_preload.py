"""Untimed preparation feedback. Only the presentation thread touches the window."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass
from time import perf_counter
from typing import Any, Literal, TypeVar

from PIL import ImageColor

from fpvs_studio.core.run_spec import RunSpec
from fpvs_studio.engines.graphics_readiness import image_render_key_for_event
from fpvs_studio.engines.psychopy_window import drawable_size_px

_T = TypeVar("_T")


@dataclass(frozen=True)
class PreparationProgress:
    run_id: str
    phase: Literal["images", "checks", "presentation"]
    prepared: int
    total: int


class ImagePreload:
    """Join every read before GL upload and shut down before technical warmup.

    A single reader lets a delayed open show the wait message even when only
    one file is scheduled. It never reads ahead or overlaps a timed frame.
    """

    def __init__(
        self, run: RunSpec, visual: Any, window: Any,
        notify: Callable[[PreparationProgress], None] | None,
    ) -> None:
        self.start = perf_counter()
        self.run_id = run.run_id
        self._visual = visual
        self._window = window
        self._background = run.display.background_color
        self._notify = notify
        self._shown = False
        self._last = self.start
        self._done = 0
        self.grids: set[tuple[int, int, int, int]] = set()
        if run.scene_stream is None:
            self._total = len({
                image_render_key_for_event(e, run_spec=run)
                for e in run.stimulus_sequence if not e.is_blank and e.image_path
            })
        else:
            self._total = sum(v.image_path is not None for v in run.scene_stream.visuals)
        self._report("images")
        self._reader = ThreadPoolExecutor(max_workers=1, thread_name_prefix="studio-image")

    def _report(self, phase: Literal["images", "checks", "presentation"]) -> None:
        if self._notify is not None:
            self._notify(PreparationProgress(self.run_id, phase, self._done, self._total))

    def _show(self) -> None:
        # Exactly one anonymous, static flip before priming. The authored
        # background replaces it on the first normal warmup or stimulus flip.
        width, height = drawable_size_px(self._window)
        try:
            r, g, b = ImageColor.getrgb(self._background)[:3]
        except ValueError:  # PsychoPy also accepts names outside Pillow's table.
            r, g, b = 0, 0, 0
        ink = "#000000" if 0.299 * r + 0.587 * g + 0.114 * b > 128 else "#FFFFFF"
        self._window.clearBuffer()
        text = self._visual.TextStim(
            self._window, text="Preparing the next condition..", units="pix",
            color=ink, height=min(height / 30, width / 23), wrapWidth=width * 0.95,
            autoLog=False,
        )
        text.draw()
        self._window.flip()
        self._shown = True

    def read(self, task: Callable[[], _T]) -> _T:
        """Only a CPU/file operation may cross this boundary."""
        if self._shown:
            return task()
        remaining = self.start + 0.5 - perf_counter()
        if remaining <= 0:
            self._show()
            return task()
        job = self._reader.submit(task)
        if wait((job,), timeout=remaining).not_done:
            self._show()
        return job.result()

    def prepared(self, source: tuple[int, int], target: tuple[int, int]) -> None:
        self.grids.add((*source, *target))
        self._done += 1
        now = perf_counter()
        if self._done == self._total or now - self._last >= 0.25:
            self._report("images")
            self._last = now

    def checking(self) -> None:
        self._report("checks")

    def close(self) -> None:
        self._reader.shutdown(wait=True, cancel_futures=True)

    def finish(self) -> None:
        self._report("presentation")
