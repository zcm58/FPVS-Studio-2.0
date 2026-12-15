"""Synthetic inputs for the Windows handoff probe. Only use a private temporary root."""

from __future__ import annotations

from math import cos, sin, tau
from pathlib import Path

from PIL import Image, ImageDraw

from fpvs_studio.core.compiler import compile_run_spec
from fpvs_studio.core.enums import DutyCycleMode
from fpvs_studio.core.models import (
    Condition,
    DisplaySettings,
    FixationTaskSettings,
    ImageResolution,
    ProjectFile,
    ProjectMeta,
    ProjectPresentationSettings,
    ProjectSettings,
    SessionSettings,
    StimulusSet,
)
from fpvs_studio.core.run_spec import RunSpec
from fpvs_studio.tools.figure_style import FIGURE_EXPORT_DPI

_CREAM = "#FAF7EF"
_SEED = 311
_DPI = (FIGURE_EXPORT_DPI, FIGURE_EXPORT_DPI)


def build_project(root: Path, *, fullscreen: bool = False) -> ProjectFile:
    """Create two 6 Hz cycles of four disks and a diamond, without fixation targets."""
    sets = []
    for role in ("base", "oddball"):
        folder = f"stimuli/original-images/{role}"
        (root / folder).mkdir(parents=True, exist_ok=True)
        for index, shift in enumerate((-18, 0, 18)):
            image = Image.new("RGB", (256, 256), "#303C46")
            draw = ImageDraw.Draw(image)
            x = 128 + shift
            if role == "base":
                draw.ellipse((x - 60, 68, x + 60, 188), fill="#596976")
            else:
                draw.polygon([(x, 53), (x + 75, 128), (x, 203), (x - 75, 128)], fill="#596976")
            image.save(root / folder / f"{index}.png", dpi=_DPI)
        sets.append(StimulusSet(
            set_id=role, name=role.title(), source_dir=folder,
            resolution=ImageResolution(width_px=256, height_px=256), image_count=3,
        ))

    # Fullscreen uses Studio's default cross lead-in, within the engine warmup.
    presentation = ProjectPresentationSettings()
    if not fullscreen:
        presentation.pre_stream_fixation_seconds = 0
    return ProjectFile(
        meta=ProjectMeta(project_id="probe", name="Handoff", template_id="fpvs_6hz_every5_v1"),
        settings=ProjectSettings(
            display=DisplaySettings(background_color="#303C46"),
            presentation=presentation,
            session=SessionSettings(block_count=1, session_seed=_SEED),
            fixation_task=FixationTaskSettings(
                show_cross=fullscreen, enabled=False, accuracy_task_enabled=False,
                participant_tutorial_enabled=False,
            ),
        ),
        stimulus_sets=sets,
        conditions=[Condition(
            condition_id="shapes", name="Shapes", base_stimulus_set_id="base",
            oddball_stimulus_set_id="oddball", sequence_count=1,
            oddball_cycle_repeats_per_sequence=2, duty_cycle_mode=DutyCycleMode.CONTINUOUS,
        )],
    )


def build_stream(root: Path, *, fullscreen: bool = False) -> RunSpec:
    project = build_project(root, fullscreen=fullscreen)
    return compile_run_spec(
        project, project_root=root, refresh_hz=60.0, random_seed=_SEED, run_id="handoff-probe",
    )


def make_cards(root: Path) -> list[str]:
    """Eight text-free pictures with different silhouettes, in stable item order."""
    folder = root.resolve() / "cards"
    folder.mkdir(parents=True, exist_ok=True)
    urls = []
    for subject in ("sun", "mountains", "mug", "leaf", "balloon", "sailboat", "moon", "flower"):
        image = Image.new("RGB", (720, 720), _CREAM)
        draw = ImageDraw.Draw(image)
        if subject == "sun":
            for i in range(12):
                a = i * tau / 12
                draw.line([(360 + r * cos(a), 360 + r * sin(a)) for r in (189, 255)],
                          fill="#DC661C", width=28)
            draw.ellipse((215, 215, 505, 505), fill="#F4A21D")
        elif subject == "mountains":
            draw.ellipse((417, 138, 543, 264), fill="#F49A45")
            draw.polygon([(90, 534), (304, 147), (516, 534)], fill="#315D86")
            draw.polygon([(219, 300), (304, 147), (390, 303), (300, 263)], fill="#ABDFE8")
            draw.polygon([(297, 534), (485, 273), (635, 534)], fill="#408F93")
        elif subject == "mug":
            draw.ellipse((374, 292, 605, 502), outline="#963B31", width=45)
            draw.rounded_rectangle((143, 253, 482, 578), radius=76, fill="#D7523A")
            draw.rectangle((143, 253, 482, 365), fill="#D7523A")
            draw.rectangle((143, 377, 482, 422), fill="#FFB354")
            for x in (241, 312, 383):
                draw.line([(x, 194), (x + 14, 154), (x, 111)], fill="#806248", width=20)
        elif subject == "leaf":
            draw.polygon([(173, 536), (154, 382), (216, 250), (364, 169), (575, 126),
                          (549, 331), (464, 471), (342, 536)], fill="#489863")
            draw.line([(122, 598), (475, 236)], fill="#1E5848", width=32)
            for x in (262, 351):
                draw.line([(x, 720 - x - 116), (x, 720 - x), (x + 116, 720 - x)],
                          fill="#1E5848", width=21)
        elif subject == "balloon":
            draw.line([(358, 441), (322, 515), (370, 564), (337, 631)],
                      fill="#762854", width=13)
            draw.polygon([(323, 479), (360, 405), (397, 479)], fill="#B3346B")
            draw.ellipse((194, 82, 526, 453), fill="#D95185")
            draw.arc((249, 137, 471, 397), 195, 257, fill="#FFCDC9", width=27)
        elif subject == "sailboat":
            draw.rectangle((340, 106, 366, 467), fill="#284D67")
            draw.polygon([(309, 171), (309, 403), (126, 403)], fill="#E6A32F")
            draw.polygon([(386, 131), (386, 403), (579, 403)], fill="#2A989A")
            draw.polygon([(93, 444), (624, 444), (517, 571), (202, 571)], fill="#284D67")
        elif subject == "moon":
            draw.ellipse((136, 125, 590, 579), fill="#595892")
            draw.ellipse((258, 47, 656, 455), fill=_CREAM)
            draw.polygon([(477, 122), (502, 208), (582, 232), (502, 258), (477, 344),
                          (451, 258), (371, 232), (451, 208)], fill="#DB952B")
        else:
            for i in range(7):
                a = i * tau / 7
                x, y = 360 + 151 * sin(a), 360 - 151 * cos(a)
                draw.ellipse((x - 92, y - 92, x + 92, y + 92), fill="#C1494B")
            draw.ellipse((269, 269, 451, 451), fill="#FFC251")
        path = folder / f"{subject}.png"
        image.resize((240, 240), Image.Resampling.LANCZOS).save(path, dpi=_DPI)
        urls.append(path.as_uri())
    return urls
