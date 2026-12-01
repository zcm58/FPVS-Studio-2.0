"""Runtime orchestration package for launched FPVS sessions. Its modules consume compiled
RunSpec and SessionPlan artifacts, add machine-specific launch settings, and return
neutral execution summaries plus exports. The package owns execution flow above the
engine seam, not editable project modeling or preprocessing."""

from importlib import import_module
from typing import TYPE_CHECKING

from fpvs_studio.runtime.export_modes import (
    EXPORT_MODE_COMPACT,
    EXPORT_MODE_FULL,
)

if TYPE_CHECKING:
    from fpvs_studio.runtime.launcher import (
        LaunchSettings,
        LaunchSettingsError,
        launch_run,
        launch_session,
    )

__all__ = [
    "EXPORT_MODE_COMPACT",
    "EXPORT_MODE_FULL",
    "LaunchSettings",
    "LaunchSettingsError",
    "launch_run",
    "launch_session",
]


def __getattr__(name: str) -> object:
    """Load the launcher on demand so journal and report imports can stand alone."""
    if name == "launcher":
        return import_module(".launcher", __name__)
    if name in __all__:
        value = getattr(import_module(".launcher", __name__), name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()).union(__all__, {"launcher"}))
