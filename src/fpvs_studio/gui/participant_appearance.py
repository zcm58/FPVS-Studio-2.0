"""Freeze appearance for one Windows visit without changing compiled scientific data."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from fpvs_studio.core.models import ProjectFile
from fpvs_studio.core.participant_design import ElementLayout, ScreenDesign
from fpvs_studio.core.task_models import TaskStep
from fpvs_studio.engines.base import PresentationEngine
from fpvs_studio.engines.psychopy_preload import PreparationProgress
from fpvs_studio.engines.registry import EngineFactory


@dataclass(frozen=True)
class PageAppearance:
    design: ScreenDesign
    # Preserve authored slots separately from the compiler's realized item order.
    item_ids: tuple[str, ...]


Appearances = dict[tuple[str, str, str], PageAppearance]


def _snapshot(step: TaskStep, page: str, design: ScreenDesign) -> ScreenDesign:
    """One moved control fixes the reference geometry of its exact-layout group."""
    snapshot = design.model_copy(deep=True)
    if step.layout_mode.value == "exact" and not step.questions and any(
        item.box is not None and key not in design.panels
        for key, item in design.elements.items()
    ):
        from fpvs_studio.gui.condition_task_drafts import step_to_draft
        from fpvs_studio.gui.designer_layout import build_screen

        # Mixing individually placed controls with freshly calibrated neighbors
        # can overlap otherwise valid answers. Style-only edits keep calibration.
        reference = build_screen(step_to_draft(step), page, design)
        for element in reference.elements:
            override = snapshot.elements.get(element.id, ElementLayout())
            snapshot.elements[element.id] = override.model_copy(update={"box": element.box})
    return snapshot


def collect_appearances(project: ProjectFile) -> Appearances:
    pages: Appearances = {}
    for module in project.task_modules:
        for step in module.steps:
            if not step.screen_designs:
                continue
            items = step.items
            if step.randomize_positions:
                # The compiler emits stationary content first, then shuffled choices.
                items = sorted(items, key=lambda item: item.selectable)
            slots = {q.question_id: tuple(o.option_id for o in q.options) for q in step.questions}
            # Shuffling draw order alone keeps an exact item's coordinates with
            # its identity. Slot shuffles and linked memory actually move content.
            if not step.questions and (
                step.layout_mode.value != "exact" or step.randomize_positions or module.image_memory
            ):
                slots["step"] = tuple(item.item_id for item in items)
            for page, design in step.screen_designs.items():
                pages[module.task_id, step.step_id, page] = PageAppearance(
                    _snapshot(step, page, design), slots.get(page, ()),
                )
    return pages


def participant_engine_factory(
    project: ProjectFile | None, *, project_root: Path | None = None,
    progress: Callable[[PreparationProgress], None] | None = None,
) -> EngineFactory:
    from fpvs_studio.core.participant_portability import (
        participant_font_families,
        validate_participant_fonts,
    )

    if project is not None and project_root is not None:
        validate_participant_fonts(project, project_root)
    pages = collect_appearances(project) if project is not None else {}
    families = participant_font_families(project) if project is not None else frozenset()
    defaults = (
        project.participant_style.model_copy(deep=True)
        if project is not None and project.participant_style else None
    )

    def create() -> PresentationEngine:
        from fpvs_studio.engines.participant_engine import ParticipantEngine
        from fpvs_studio.gui.participant_playback import QtPresenter

        engine = ParticipantEngine(QtPresenter(pages, defaults=defaults, families=families))
        engine.preparation_progress = progress
        return engine

    return create
