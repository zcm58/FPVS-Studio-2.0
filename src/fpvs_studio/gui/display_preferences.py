"""User-profile display settings and placement for Studio windows."""

from __future__ import annotations

import logging

from pydantic import BaseModel, Field, ValidationError, field_validator
from PySide6.QtGui import QGuiApplication, QScreen
from PySide6.QtWidgets import QWidget

from fpvs_studio.core.models import DisplaySettings
from fpvs_studio.core.validation import approved_monitor_refresh_rate

DISPLAY_PREFERENCES_KEY = "display/preferences"
_EXPERIMENT_DISPLAY_PROPERTY = "studioPreferredExperimentDisplay"
_LOGGER = logging.getLogger(__name__)


class ProjectDisplayDefaults(BaseModel, frozen=True):
    """The authored fields shared by new projects and the restore action."""

    screen_width_px: int = Field(ge=1, le=32768)
    screen_height_px: int = Field(ge=1, le=32768)
    preferred_refresh_hz: float | None = None
    screen_width_cm: float | None = Field(default=None, ge=1, le=500)

    @field_validator("preferred_refresh_hz")
    @classmethod
    def _supported_refresh(cls, value: float | None) -> float | None:
        if value is None:
            return None
        rate = approved_monitor_refresh_rate(value)
        if rate is None:
            raise ValueError("Choose a supported project refresh rate.")
        return rate

    def updates(self) -> dict[str, object]:
        updates = self.model_dump()
        if self.screen_width_cm is None:
            updates.pop("screen_width_cm")
        return {**updates, "use_current_screen_resolution": False}

    def matches(self, display: DisplaySettings) -> bool:
        return all(getattr(display, name) == value for name, value in self.updates().items())


class StudioDisplayPreferences(BaseModel, frozen=True):
    """Local display roles and optional display defaults for new projects."""

    studio_display: tuple[str, str, str, str] | None = None
    experiment_display: str | None = None
    project_defaults: ProjectDisplayDefaults | None = None


def read_display_preferences(raw: object) -> StudioDisplayPreferences:
    if isinstance(raw, str):
        try:
            return StudioDisplayPreferences.model_validate_json(raw)
        except ValidationError:
            _LOGGER.warning("Ignoring an invalid Studio display preferences record.")
    return StudioDisplayPreferences()


def studio_screen_key(screen: QScreen) -> tuple[str, str, str, str]:
    return screen.name(), screen.manufacturer(), screen.model(), screen.serialNumber()


def resolve_studio_screen(key: tuple[str, str, str, str] | None) -> QScreen | None:
    if key is None:
        return QGuiApplication.primaryScreen()
    matches = [screen for screen in QGuiApplication.screens() if studio_screen_key(screen) == key]
    return matches[0] if len(matches) == 1 else None


def place_studio_window(window: QWidget, preferences: StudioDisplayPreferences) -> None:
    if preferences.studio_display is None:
        return
    screen = resolve_studio_screen(preferences.studio_display)
    if screen is not None and window.screen() != screen:
        window.move(screen.availableGeometry().center() - window.rect().center())


def set_preferred_experiment_display(
    window: QWidget, preferences: StudioDisplayPreferences,
) -> None:
    window.setProperty(_EXPERIMENT_DISPLAY_PROPERTY, preferences.experiment_display)


def preferred_experiment_display(widget: QWidget) -> str | None:
    owner: QWidget | None = widget.window()
    while owner is not None:
        value = owner.property(_EXPERIMENT_DISPLAY_PROPERTY)
        if isinstance(value, str) and value:
            return value
        parent = owner.parentWidget()
        owner = None if parent is None else parent.window()
    return None
