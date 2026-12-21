"""Record explicit detection decisions immediately after each trial's offset flip."""

from __future__ import annotations

import csv
import os
from collections import Counter
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from uuid import uuid4

from fpvs_studio.core.execution import DetectionSummary
from fpvs_studio.core.paths import resolve_project_relative_path
from fpvs_studio.core.run_spec import RunSpec
from fpvs_studio.engines.base import DetectionAnswer, DetectionHooks
from fpvs_studio.runtime.gamepad import ButtonPress, ControllerError, button_name, open_gamepad
from fpvs_studio.runtime.reporting_csv import write_csv


def _cell(text: str) -> str:
    if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(("\t", "\r", "\n")):
        return "'" + text
    return text


def outcome(present: bool, answer: bool | None) -> str:
    if answer is None:
        return "omission"
    if present:
        return "hit" if answer else "miss"
    return "false_alarm" if answer else "correct_rejection"


class DetectionRecorder:
    """One append-only CSV per run, also in test mode and with detailed exports off."""

    def __init__(
        self, spec: RunSpec, root: Path, *, participant: str, visit: int | None,
        session: str | None, options: Mapping[str, object] | None,
        drain: Callable[[], None],
    ) -> None:
        recipe = spec.detection
        if recipe is None:
            raise ValueError("Missing explicit detection design.")
        self.recipe = recipe
        self.spec = spec
        self.counts: Counter[str] = Counter()
        self._edge = ButtonPress()
        self._drain = drain
        device, binding = open_gamepad() if recipe.gamepad else (None, None)

        def read_button() -> int | None:
            assert device is not None
            try:
                return self._edge.poll(device.read())
            except (ControllerError, OSError) as exc:
                raise ControllerError(
                    "Gamepad disconnected or unreadable. Detection stopped. "
                    "Reconnect and verify Yes and No before restarting."
                ) from exc

        self.hooks = DetectionHooks(
            self._before_prompt, self.record,
            read_button if device else None,
            binding.yes if binding else None, binding.no if binding else None,
            (button_name(binding.device, binding.yes), button_name(binding.device, binding.no))
            if binding else None,
        )
        mode = "recording"
        if (options or {}).get("experiment_test_mode"):
            mode = "test"
        elif (options or {}).get("pilot_mode"):
            mode = "pilot"
        self.identifiers = (
            _cell(participant), visit, session, _cell(spec.run_id),
            _cell(spec.condition.name), mode,
        )
        self.relative = f"logs/explicit_detection/{mode}_{uuid4().hex}.csv"
        self.path = resolve_project_relative_path(root, self.relative)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.marker_plan_relative: str | None = None
        if recipe.event_markers is not None:
            self.marker_plan_relative = self.relative.removesuffix(".csv") + "_marker_plan.csv"
            write_csv(
                resolve_project_relative_path(root, self.marker_plan_relative),
                ("participant", "visit", "session", "run", "condition", "mode",
                 "trial", "image_position", "stimulus_frame", "marker_code", "marker_role",
                 "stimulus_role", "image"),
                self._marker_plan_rows(),
            )
        # Fail before the first stimulus if the output location is unavailable.
        with self.path.open("x", newline="", encoding="utf-8-sig") as stream:
            csv.writer(stream).writerow((
                "participant", "visit", "session", "run", "condition", "mode",
                "trial", "first_frame", "last_frame", "question", "oddball_present",
                "oddball_position", "answer", "source", "control", "rt_ms", "correct",
                "outcome", *(f"image_{i + 1}" for i in range(recipe.images_per_trial)),
            ))

    def _marker_plan_rows(self) -> Iterator[tuple[object, ...]]:
        for event in self.spec.trigger_events:
            frame = event.frame_index
            if frame < 0:
                trial_number = position = role = image = None
            else:
                index = frame // self.spec.display.frames_per_stimulus
                trial, slot = divmod(index, self.recipe.images_per_trial)
                trial_number, position = trial + 1, slot + 1
                stimulus = self.spec.stimulus_sequence[index]
                role = stimulus.role
                image = _cell(Path(stimulus.image_path or stimulus.stimulus_id).name)
            yield (
                *self.identifiers, trial_number, position, frame, event.code,
                event.label, role, image,
            )

    def _before_prompt(self) -> None:
        self._drain()
        self._edge = ButtonPress()

    def record(self, trial: int, response: DetectionAnswer) -> None:
        recipe = self.recipe
        if trial != self.counts.total() + 1 or trial > recipe.trials:
            raise ValueError("Unexpected detection trial number.")
        size = recipe.images_per_trial
        start = (trial - 1) * size
        images = self.spec.stimulus_sequence[start:start + size]
        present = images[recipe.oddball_position - 1].role == "oddball"
        result = outcome(present, response.answer)
        answer = response.answer
        rt = response.reaction_time_s
        if answer is not None and (
            not getattr(recipe, response.source, False) or rt is None or not 0 <= rt < float("inf")
        ):
            raise ValueError("Invalid detection input or response time.")
        frames = self.spec.display.frames_per_stimulus
        with self.path.open("a", newline="", encoding="utf-8") as stream:
            csv.writer(stream).writerow((
                *self.identifiers, trial, start * frames, (start + size) * frames - 1,
                _cell(recipe.question), int(present), recipe.oddball_position if present else None,
                None if answer is None else ("Yes" if answer else "No"),
                response.source, response.control, None if rt is None else round(rt * 1000, 3),
                None if answer is None else int(present == answer), result,
                *(_cell(Path(event.image_path or event.stimulus_id).name) for event in images),
            ))
            stream.flush()
            os.fsync(stream.fileno())
        self.counts[result] += 1

    def summary(self, *, aborted: bool) -> DetectionSummary:
        counts = self.counts
        if not aborted and (counts.total() != self.recipe.trials or counts["omission"]):
            raise ValueError("Detection playback ended without all required decisions.")
        answered = counts.total() - counts["omission"]
        correct = counts["hit"] + counts["correct_rejection"]
        return DetectionSummary(
            results_file=self.relative, marker_plan_file=self.marker_plan_relative,
            hits=counts["hit"], misses=counts["miss"],
            correct_rejections=counts["correct_rejection"], false_alarms=counts["false_alarm"],
            omissions=counts["omission"], accuracy=correct / answered if answered else None,
        )
