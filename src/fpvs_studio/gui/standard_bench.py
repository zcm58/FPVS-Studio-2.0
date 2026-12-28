"""Ephemeral input to Studio's ordinary FPVS compiler for guided timing checks."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw

from fpvs_studio.core.enums import DutyCycleMode
from fpvs_studio.core.models import (
    Condition,
    DisplaySettings,
    FixationTaskSettings,
    ImageResolution,
    ProjectFile,
    ProjectMeta,
    ProjectSettings,
    ProtocolSettings,
    SessionSettings,
    StimulusSet,
    TriggerSettings,
)
from fpvs_studio.core.paths import filesystem_path

STANDARD_PROTOCOL = "fpvs-6hz-v1"
STANDARD_NOTE_KEYS = {"standard_protocol", "standard_cycles"}
_SIZE = 256


def standard_notes(cycles: int) -> dict[str, str]:
    if type(cycles) is not int or cycles not in (12, 120):
        raise ValueError("Choose the short (12 cycles) or full (120 cycles) standard test.")
    return {"standard_protocol": STANDARD_PROTOCOL, "standard_cycles": str(cycles)}


def standard_project(cycles: int) -> ProjectFile:
    """Build the fixed protocol in memory, independent of the current study and its seeds."""
    standard_notes(cycles)
    return ProjectFile(
        meta=ProjectMeta(
            project_id=STANDARD_PROTOCOL,
            name="Standard photodiode test",
            template_id="fpvs_6hz_every5_v1",
        ),
        settings=ProjectSettings(
            display=DisplaySettings(use_current_screen_resolution=True, background_color="#808080"),
            protocol=ProtocolSettings(base_hz=6, oddball_every_n=5),
            session=SessionSettings(
                block_count=1, session_seed=0, randomization_mode="fixed",
                stimulus_seed=1, fixation_seed=2,
            ),
            triggers=TriggerSettings(oddball_trigger_code=55),
            fixation_task=FixationTaskSettings(
                show_cross=False, enabled=False, accuracy_task_enabled=False,
                participant_tutorial_enabled=False,
            ),
        ),
        conditions=[
            Condition(
                condition_id="standard", name="Standard", sequence_count=1,
                base_stimulus_set_id="base", oddball_stimulus_set_id="oddball",
                oddball_cycle_repeats_per_sequence=cycles, trigger_code=1,
                duty_cycle_mode=DutyCycleMode.SINUSOIDAL,
            ),
        ],
        stimulus_sets=[
            StimulusSet(
                set_id=role, name=role.title(), source_dir=f"stimuli/original-images/{role}",
                image_count=2, resolution=ImageResolution(width_px=_SIZE, height_px=_SIZE),
            )
            for role in ("base", "oddball")
        ],
    )


@contextmanager
def standard_inputs(studio_root: Path, cycles: int) -> Iterator[tuple[ProjectFile, Path]]:
    """Keep generated, equal-mean base and oddball gratings alive through playback."""
    project = standard_project(cycles)
    # The timing launcher saves durable evidence in app_data_dir(asset_root.parent).
    # Only these temporary stimulus files belong in the disposable directory.
    directory = filesystem_path(studio_root)
    directory.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=directory, prefix=".fpvs-bench-") as temp:
        for stimulus in project.stimulus_sets:
            assert stimulus.source_dir is not None
            folder = Path(temp) / stimulus.source_dir
            folder.mkdir(parents=True)
            for index in range(stimulus.image_count):
                with Image.new("RGB", (_SIZE, _SIZE), "black") as image:
                    draw = ImageDraw.Draw(image)
                    for start in range(16 * index, _SIZE, 32):
                        if stimulus.set_id == "base":
                            box = (start, 0, start + 15, _SIZE - 1)
                        else:
                            box = (0, start, _SIZE - 1, start + 15)
                        draw.rectangle(box, fill="white")
                    image.save(folder / f"{index}.png")
        yield project, studio_root / Path(temp).name
