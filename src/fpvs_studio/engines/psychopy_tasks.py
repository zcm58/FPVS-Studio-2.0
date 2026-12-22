"""PsychoPy rendering for engine-neutral modular task screens.

Task screens are deliberately outside the FPVS frame clock. The helper only renders
one already-resolved screen and returns raw input; runtime owns sequencing, repeats,
branching, correctness, and response persistence.
"""

from __future__ import annotations

import logging
from collections import deque
from collections.abc import Callable
from dataclasses import replace
from importlib import import_module
from math import isfinite
from pathlib import Path
from typing import Any, TypedDict

from fpvs_studio.assets import bundled_task_font_path
from fpvs_studio.core.paths import resolve_project_relative_path
from fpvs_studio.core.task_models import numeric_step_aligned
from fpvs_studio.engines.base import ResolvedTaskItem, ResolvedTaskStep, TaskEngineInput
from fpvs_studio.engines.psychopy_stimuli import (
    ConditionResourceCleanupError,
    ConditionResourcePreparationError,
    release_stimuli,
)
from fpvs_studio.engines.psychopy_task_cursor import TaskCursor
from fpvs_studio.runtime.gamepad import ContinuePress
from fpvs_studio.runtime.gamepad_input import ResponsePress

_TEXT_RESPONSE_KINDS = frozenset({"short_text", "long_text", "numeric"})
_CHOICE_RESPONSE_KINDS = frozenset({"single_choice", "multiple_choice", "rating"})
_EDITABLE_TEXT_RESPONSE_KINDS = frozenset({"short_text", "long_text"})
_REGISTERED_BUNDLED_TASK_FONTS: set[str] = set()
LOGGER = logging.getLogger(__name__)


class _KeyResult(TypedDict):
    aborted: bool
    submitted_key: str | None
    response_key: str | None
    key_rt: float | None
    key_duration: float | None
    response_text: str


class _MouseClick(TypedDict):
    buttons: tuple[int, ...]
    button: int | None
    position: tuple[float, float]


class _TaskMousePresses:
    """Retain Pyglet presses even when a release arrives in the same event pump."""

    def __init__(self, window: Any) -> None:
        self._window = window
        self._handle = window.winHandle
        self._pending: deque[tuple[int, tuple[float, float]]] = deque()
        self._armed = False
        self._handle.push_handlers(on_mouse_press=self._on_mouse_press)

    def _on_mouse_press(self, x: float, y: float, button: int, modifiers: int) -> None:
        # Leave the event unhandled so PsychoPy and editable text controls receive it.
        if not self._armed:
            return
        button_index = {1: 0, 2: 1, 4: 2}.get(button)
        if button_index is not None:
            scale = float(self._window.getContentScaleFactor())
            position = (
                float(x) * scale - _window_width(self._window) / 2.0,
                float(y) * scale - _window_height(self._window) / 2.0,
            )
            self._pending.append((button_index, position))

    def arm(self) -> None:
        self._armed = True

    def next_click(self) -> _MouseClick:
        # Use this window's native input throughout; legacy Mouse has separate global state.
        self._handle.dispatch_events()
        buttons = (0, 0, 0)
        if not self._pending:
            return {"buttons": buttons, "button": None, "position": (0.0, 0.0)}
        button, position = self._pending.popleft()
        return {"buttons": buttons, "button": button, "position": position}

    def close(self) -> None:
        self._armed = False
        self._handle.remove_handlers(on_mouse_press=self._on_mouse_press)
        self._pending.clear()


class _TaskScreenStimuli:
    """Reuse each visible text/control slot for the lifetime of one task screen."""

    def __init__(self, visual: Any, window: Any) -> None:
        self._visual = visual
        self._window = window
        self.stimuli: dict[str, Any] = {}
        self._properties: dict[str, dict[str, Any]] = {}

    def draw(self, slot: str, kind: str, **properties: Any) -> None:
        self.prepare(slot, kind, **properties).draw()

    def prepare(self, slot: str, kind: str, **properties: Any) -> Any:
        stimulus = self.stimuli.get(slot)
        if stimulus is None:
            stimulus = getattr(self._visual, kind)(self._window, **properties)
            self.stimuli[slot] = stimulus
        else:
            previous_properties = self._properties[slot]
            for name, value in properties.items():
                if value != previous_properties[name]:
                    setattr(stimulus, name, value)
        self._properties[slot] = properties
        return stimulus


def render_task_step(
    *,
    visual: Any,
    core: Any,
    event: Any,
    window: Any,
    keyboard: Any,
    project_root: Path,
    step: ResolvedTaskStep,
    is_aborted: Any,
    set_aborted: Any,
    cursor_factory: Callable[[Any], TaskCursor] | None = None,
) -> TaskEngineInput:
    """Render one modular task step and collect a neutral response."""

    _register_bundled_task_font(step.font_family)
    item_stimuli = _prepare_item_stimuli(
        visual=visual,
        window=window,
        project_root=project_root,
        items=step.items,
        font_family=step.font_family,
    )
    screen_stimuli = _TaskScreenStimuli(visual, window)
    failed = False
    try:
        step = _fit_task_content(window, step, item_stimuli, screen_stimuli)
        return _render_prepared_task_step(
            visual=visual, core=core, event=event, window=window, keyboard=keyboard,
            step=step, item_stimuli=item_stimuli, screen_stimuli=screen_stimuli,
            is_aborted=is_aborted, set_aborted=set_aborted,
            cursor_factory=cursor_factory,
        )
    except BaseException:
        failed = True
        raise
    finally:
        report = release_stimuli(
            item_stimuli, additional_stimuli=tuple(screen_stimuli.stimuli.values()),
        )
        screen_stimuli.stimuli.clear()
        if not report.succeeded and not failed:
            raise ConditionResourceCleanupError(report)


def _render_prepared_task_step(
    *,
    visual: Any,
    core: Any,
    event: Any,
    window: Any,
    keyboard: Any,
    step: ResolvedTaskStep,
    item_stimuli: dict[str, Any],
    screen_stimuli: _TaskScreenStimuli,
    is_aborted: Any,
    set_aborted: Any,
    cursor_factory: Callable[[Any], TaskCursor] | None = None,
) -> TaskEngineInput:
    """Run one screen while its caller owns prepared items on every exit path."""

    displayed_item_ids = tuple(item.item_id for item in step.items)
    selected_item_ids: list[str] = []
    response_text = ""
    last_response_key: str | None = None
    last_key_reaction_time_s: float | None = None
    last_key_duration_s: float | None = None
    validation_message: str | None = None
    task_clock = core.Clock()
    text_box, submitted_from_text_box = _prepare_text_box(
        visual=visual,
        window=window,
        step=step,
    )
    previous_mouse_visible = None
    previous_background = None
    mouse_presses = None
    task_cursor = None
    mouse = None
    previous_buttons: tuple[int, ...] = (0, 0, 0)
    failed = False
    try:
        previous_mouse_visible = getattr(window, "mouseVisible", None)
        mouse_response_kinds = _CHOICE_RESPONSE_KINDS | _EDITABLE_TEXT_RESPONSE_KINDS
        if step.response_kind in mouse_response_kinds:
            if cursor_factory is not None:
                task_cursor = cursor_factory(window)
            window.mouseVisible = True
            if getattr(window, "winType", None) == "pyglet":
                mouse_presses = _TaskMousePresses(window)
            else:
                mouse = event.Mouse(win=window)
                previous_buttons = tuple(mouse.getPressed())

        call_on_flip = getattr(window, "callOnFlip", None)
        reset_task_clock = getattr(task_clock, "reset", None)

        def reset_text_input() -> None:
            if text_box is not None:
                text_box.text = ""
                submitted_from_text_box[0] = False

        if callable(call_on_flip):
            # Keyboard clearing can dispatch native mouse events after the swap.
            # Capture those visible-screen clicks while still ignoring pre-swap input.
            if mouse_presses is not None:
                call_on_flip(mouse_presses.arm)
            call_on_flip(keyboard.clearEvents)
            call_on_flip(reset_text_input)
            keyboard_clock = getattr(keyboard, "clock", None)
            reset_keyboard_clock = getattr(keyboard_clock, "reset", None)
            if callable(reset_keyboard_clock):
                call_on_flip(reset_keyboard_clock)
            if callable(reset_task_clock):
                call_on_flip(reset_task_clock)
        else:
            keyboard.clearEvents()
            reset_text_input()
            keyboard_clock = getattr(keyboard, "clock", None)
            reset_keyboard_clock = getattr(keyboard_clock, "reset", None)
            if callable(reset_keyboard_clock):
                reset_keyboard_clock()
            if callable(reset_task_clock):
                reset_task_clock()

        previous_background = (
            (window.colorSpace, window.color) if step.background_rgb is not None else None
        )
        presented_frames = 0
        if step.background_rgb is not None:
            window.colorSpace = "rgb"
            window.color = step.background_rgb
        passive_key_list = (
            _key_list_for_step(step)
            if step.duration_s is not None and step.response_kind == "none"
            else None
        )
        navigation = ContinuePress.open() if step.allows_controller_continue else None
        answers = ResponsePress.for_task(step.controller_response_keys)
        while True:
            elapsed_s = float(task_clock.getTime())
            if is_aborted():
                return _task_input(
                    step,
                    aborted=True,
                    selected_item_ids=tuple(selected_item_ids),
                    text_value=response_text or None,
                    reaction_time_s=elapsed_s,
                    displayed_item_ids=displayed_item_ids,
                )

            _draw_step(
                visual=visual,
                window=window,
                step=step,
                item_stimuli=item_stimuli,
                selected_item_ids=selected_item_ids,
                response_text=response_text,
                validation_message=validation_message,
                text_box=text_box,
                screen_stimuli=screen_stimuli,
            )
            window.flip()
            presented_frames += 1
            if (
                mouse_presses is not None and presented_frames == 1
                and not callable(call_on_flip)
            ):
                mouse_presses.arm()

            key_result = _handle_keys(
                keyboard=keyboard,
                step=step,
                response_text=response_text,
                selected_item_ids=selected_item_ids,
                native_text_input=text_box is not None,
                passive_key_list=passive_key_list,
            )
            if answers:
                button = answers.poll()
                if (button and not key_result["aborted"] and not key_result["submitted_key"]
                        and not key_result["response_key"]):
                    if step.response_kind == "raw_key":
                        key_result["submitted_key"] = button
                    else:
                        key_result["response_key"] = button
                    key_result["key_rt"] = float(task_clock.getTime())
                    key_result["key_duration"] = None
            response_text = _text_box_value(text_box, fallback=str(key_result["response_text"]))
            response_text = response_text[: step.maximum_text_length]
            if text_box is not None and _text_box_value(text_box) != response_text:
                text_box.text = response_text
            submitted_key = key_result["submitted_key"]
            if submitted_from_text_box[0]:
                submitted_key = step.submit_key
                submitted_from_text_box[0] = False
            if key_result["response_key"] is not None:
                last_response_key = str(key_result["response_key"])
                last_key_reaction_time_s = _optional_float(key_result["key_rt"])
                last_key_duration_s = _optional_float(key_result["key_duration"])
            if key_result["aborted"]:
                set_aborted()
                return _task_input(
                    step,
                    aborted=True,
                    key="escape",
                    selected_item_ids=tuple(selected_item_ids),
                    text_value=response_text or None,
                    reaction_time_s=float(task_clock.getTime()),
                    displayed_item_ids=displayed_item_ids,
                )

            if mouse_presses is not None or mouse is not None:
                if mouse_presses is not None:
                    click = mouse_presses.next_click()
                else:
                    click = _new_mouse_click(mouse, previous_buttons)
                    previous_buttons = click["buttons"]
                click_button = click["button"]
                click_position = click["position"]
                if click_button is not None:
                    if _has_submit_control(step) and _point_in_box(
                        click_position,
                        box_position=_text_submit_position(window),
                        size=_text_submit_size(window),
                    ):
                        completed = _completed_input(
                            step,
                            key="mouse-submit",
                            selected_item_ids=selected_item_ids,
                            response_text=response_text,
                            reaction_time_s=float(task_clock.getTime()),
                            displayed_item_ids=displayed_item_ids,
                        )
                        if completed is not None:
                            return replace(
                                completed,
                                mouse_position_px=click_position,
                                mouse_button=click_button,
                            )
                        validation_message = _validation_message(
                            step, selected_item_ids, response_text
                        )
                        continue
                    clicked_item = _item_at_position(
                        step.items,
                        stimuli=item_stimuli,
                        x=float(click_position[0]),
                        y=float(click_position[1]),
                    )
                    if clicked_item is not None:
                        if (
                            step.response_kind in {"single_choice", "rating"}
                            and step.submission_mode == "immediate"
                        ):
                            return _task_input(
                                step,
                                key=last_response_key,
                                key_reaction_time_s=last_key_reaction_time_s,
                                key_duration_s=last_key_duration_s,
                                selected_item_ids=(clicked_item.item_id,),
                                mouse_position_px=click_position,
                                mouse_button=click_button,
                                reaction_time_s=float(task_clock.getTime()),
                                displayed_item_ids=displayed_item_ids,
                            )
                        _toggle_selection(selected_item_ids, clicked_item.item_id)
                        if (
                            step.maximum_selections is not None
                            and len(selected_item_ids) > step.maximum_selections
                        ):
                            selected_item_ids.pop(0)
                        validation_message = None
                        immediate_multiple_complete = (
                            step.response_kind == "multiple_choice"
                            and step.submission_mode == "immediate"
                            and (
                                (
                                    step.maximum_selections is None
                                    and len(selected_item_ids)
                                    >= max(1, step.minimum_selections)
                                )
                                or (
                                    step.maximum_selections is not None
                                    and len(selected_item_ids) >= step.maximum_selections
                                )
                            )
                        )
                        if immediate_multiple_complete:
                            return _task_input(
                                step,
                                key=last_response_key,
                                key_reaction_time_s=last_key_reaction_time_s,
                                key_duration_s=last_key_duration_s,
                                selected_item_ids=tuple(selected_item_ids),
                                mouse_position_px=click_position,
                                mouse_button=click_button,
                                reaction_time_s=float(task_clock.getTime()),
                                displayed_item_ids=displayed_item_ids,
                            )

            if submitted_key is None and navigation and navigation.poll():
                submitted_key = "gamepad-continue"
            if submitted_key is not None:
                completed = _completed_input(
                    step,
                    key=last_response_key or submitted_key,
                    selected_item_ids=selected_item_ids,
                    response_text=response_text,
                    reaction_time_s=float(task_clock.getTime()),
                    displayed_item_ids=displayed_item_ids,
                )
                if completed is not None:
                    return replace(
                        completed,
                        key_reaction_time_s=last_key_reaction_time_s
                        if last_response_key is not None
                        else _optional_float(key_result["key_rt"]),
                        key_duration_s=last_key_duration_s
                        if last_response_key is not None
                        else _optional_float(key_result["key_duration"]),
                    )
                validation_message = _validation_message(step, selected_item_ids, response_text)

            elapsed_s = float(task_clock.getTime())
            duration_complete = (
                presented_frames >= step.duration_frames
                if step.duration_frames is not None
                else step.duration_s is not None and elapsed_s >= step.duration_s
            )
            if duration_complete:
                if step.clear_after_duration:
                    window.flip()
                return _task_input(
                    step,
                    reaction_time_s=elapsed_s,
                    displayed_item_ids=displayed_item_ids,
                )
            if step.timeout_s is not None and elapsed_s >= step.timeout_s:
                return _task_input(
                    step,
                    timed_out=True,
                    key=last_response_key,
                    selected_item_ids=tuple(selected_item_ids),
                    text_value=response_text or None,
                    reaction_time_s=elapsed_s,
                    displayed_item_ids=displayed_item_ids,
                )
    except BaseException:
        failed = True
        raise
    finally:
        _restore_task_input_state(
            window=window, keyboard=keyboard, step=step, text_box=text_box,
            previous_background=previous_background, previous_mouse_visible=previous_mouse_visible,
            mouse_presses=mouse_presses, task_cursor=task_cursor, failed=failed,
        )


def _restore_task_input_state(
    *, window: Any, keyboard: Any, step: ResolvedTaskStep, text_box: Any | None,
    previous_background: tuple[Any, Any] | None, previous_mouse_visible: Any, failed: bool,
    mouse_presses: _TaskMousePresses | None = None,
    task_cursor: TaskCursor | None = None,
) -> None:
    """Attempt every restoration without replacing a setup or rendering exception."""

    operations: list[tuple[str, Callable[[], None]]] = []
    if mouse_presses is not None:
        operations.append(("mouse events", mouse_presses.close))
    if previous_background is not None:
        operations.extend([
            ("background color space", lambda: setattr(
                window, "colorSpace", previous_background[0],
            )),
            ("background color", lambda: setattr(window, "color", previous_background[1])),
        ])
    if step.response_kind in _EDITABLE_TEXT_RESPONSE_KINDS:
        operations.append(("keyboard events", lambda: keyboard.clearEvents()))
    if text_box is not None:
        operations.extend([
            ("text focus", lambda: setattr(text_box, "hasFocus", False)
             if hasattr(text_box, "hasFocus") else None),
            ("text editing", lambda: setattr(text_box, "editable", False)
             if hasattr(text_box, "editable") else None),
        ])
    if task_cursor is not None:
        operations.append(("software cursor", task_cursor.close))
    if previous_mouse_visible is not None:
        operations.append(("mouse visibility", lambda: setattr(
            window, "mouseVisible", previous_mouse_visible,
        )))
    cleanup_error: Exception | None = None
    for name, restore in operations:
        try:
            restore()
        except Exception as error:
            cleanup_error = cleanup_error or error
            LOGGER.exception("Task-screen %s restoration failed.", name)
    if cleanup_error is not None and not failed:
        raise cleanup_error


def _prepare_item_stimuli(
    *,
    visual: Any,
    window: Any,
    project_root: Path,
    items: tuple[ResolvedTaskItem, ...],
    font_family: str = "Arial",
) -> dict[str, Any]:
    stimuli: dict[str, Any] = {}
    try:
        for item in items:
            if item.shape == "circle":
                stimuli[item.item_id] = visual.ShapeStim(
                    window,
                    vertices=item.circle_edges if item.circle_edges is not None else "circle",
                    units="pix",
                    pos=item.position_px,
                    size=item.size_px,
                    colorSpace="rgb",
                    fillColor=item.color,
                    lineColor=item.line_color_rgb,
                    lineWidth=item.line_width_px,
                    interpolate=True,
                    autoLog=False,
                )
                continue
            if item.image_path is not None:
                stimuli[item.item_id] = visual.ImageStim(
                    window,
                    image=str(resolve_project_relative_path(project_root, item.image_path)),
                    units="pix",
                    pos=item.position_px,
                    size=item.size_px,
                    color=item.color,
                    colorSpace="rgb",
                    autoLog=False,
                )
                continue
            stimuli[item.item_id] = visual.TextStim(
                window,
                text=item.text or "",
                font=font_family,
                units="pix",
                pos=item.position_px,
                height=item.text_height_px,
                color=item.color,
                colorSpace="rgb",
                wrapWidth=item.size_px[0] if item.size_px is not None else None,
                autoLog=False,
                **({"alignText": item.text_alignment, "anchorHoriz": "center"}
                   if item.text_alignment != "center" else {}),
            )
    except BaseException as error:
        report = release_stimuli(stimuli)
        if not report.succeeded and isinstance(error, Exception):
            raise ConditionResourcePreparationError(report) from error
        raise
    return stimuli


def _register_bundled_task_font(font_family: str) -> None:
    """Register a packaged task font once with both PsychoPy text renderers."""

    font_path = bundled_task_font_path(font_family)
    if font_path is None or font_family in _REGISTERED_BUNDLED_TASK_FONTS:
        return
    if not font_path.is_file():
        raise RuntimeError(
            f"Bundled task font '{font_family}' is missing from the FPVS Studio install."
        )
    try:
        pyglet_font = import_module("pyglet.font")
        pyglet_font.add_file(str(font_path))
        pyglet_registered = bool(pyglet_font.have_font(font_family))
        textbox2 = import_module("psychopy.visual.textbox2")
        added_fonts = textbox2.allFonts.addFontFile(str(font_path))
        matching_fonts = textbox2.allFonts.getFontsMatching(
            font_family,
            fallback=False,
        )
        resolved_font_path = font_path.resolve()
        textbox_registered = (
            bool(added_fonts)
            and any(
                Path(getattr(font_info, "path", "")).resolve()
                == resolved_font_path
                for font_info in added_fonts
            )
            and bool(matching_fonts)
            and any(
                Path(getattr(font_info, "path", "")).resolve()
                == resolved_font_path
                for font_info in matching_fonts
            )
        )
    except Exception as exc:
        raise RuntimeError(
            f"Bundled task font '{font_family}' could not be registered with PsychoPy."
        ) from exc
    if not pyglet_registered or not textbox_registered:
        raise RuntimeError(
            f"Bundled task font '{font_family}' could not be registered with PsychoPy."
        )
    _REGISTERED_BUNDLED_TASK_FONTS.add(font_family)


def _prepare_text_box(
    *, visual: Any, window: Any, step: ResolvedTaskStep
) -> tuple[Any | None, list[bool]]:
    submitted = [False]
    if step.response_kind not in {"short_text", "long_text"}:
        return None, submitted
    text_box_type = getattr(visual, "TextBox2", None)
    if text_box_type is None:
        return None, submitted
    window_height = _window_height(window)
    box_height = window_height * (0.25 if step.response_kind == "long_text" else 0.09)
    text_box = text_box_type(
        window,
        text="",
        font=step.font_family,
        units="pix",
        pos=(0, -window_height * 0.14),
        size=(_window_width(window) * 0.82, box_height),
        letterHeight=max(22.0, window_height * 0.03),
        color="white",
        borderColor="white",
        fillColor=None,
        editable=True,
        autoLog=False,
    )
    text_box.onTextCallback = lambda: _normalize_text_box_input(
        text_box,
        step=step,
        submitted=submitted,
    )
    if hasattr(text_box, "hasFocus"):
        text_box.hasFocus = True
    return text_box, submitted


def _normalize_text_box_input(
    text_box: Any,
    *,
    step: ResolvedTaskStep,
    submitted: list[bool],
) -> None:
    value = _text_box_value(text_box)
    if step.response_kind == "short_text" and value.endswith(("\n", "\r")):
        text_box.text = value.rstrip("\r\n")
        submitted[0] = True
        return
    if len(value) > step.maximum_text_length:
        text_box.text = value[: step.maximum_text_length]


def _text_box_value(text_box: Any | None, *, fallback: str = "") -> str:
    if text_box is None:
        return fallback
    value = getattr(text_box, "text", fallback)
    return str(value)


def _fit_task_content(
    window: Any,
    step: ResolvedTaskStep,
    item_stimuli: dict[str, Any],
    screen_stimuli: _TaskScreenStimuli,
) -> ResolvedTaskStep:
    """Fit positioned content before the first flip, using the drawable viewport."""
    width, height = _window_width(window), _window_height(window)
    # Leave space for the viewport-relative prompt, footer and submit control.
    top = height * 0.475
    bottom = height * 0.475
    prompt_position = step.prompt_position_px
    prompt = step.prompt or step.body or step.heading
    if prompt_position is None and (step.body or step.prompt):
        two_prompts = bool(step.body and step.prompt and step.body != step.prompt)
        top = height * (0.13 if two_prompts else 0.22)
    elif step.heading and (prompt_position is None or step.heading != prompt):
        top = height * 0.32
    if _has_submit_control(step):
        bottom = height * 0.25
    elif step.show_footer:
        bottom = height * 0.38

    boxes = [_task_item_bounds(item, item_stimuli[item.item_id]) for item in step.items]
    prompt_properties = None
    if prompt_position is not None and prompt:
        prompt_properties = _task_body_properties(window, step, prompt)
        stimulus = screen_stimuli.prepare("body", "TextStim", **prompt_properties)
        wrap = float(prompt_properties["wrapWidth"])
        text_height = float(prompt_properties["height"])
        text_width, glyph_height = getattr(stimulus, "boundingBox", (wrap, text_height))
        prompt_x = prompt_position[0] + _text_content_offset_x(stimulus, "center")
        boxes.append((prompt_x, prompt_position[1], text_width, glyph_height))
    if not boxes:
        return step

    horizontal = max(abs(x) + item_width / 2 for x, _, item_width, _ in boxes)
    upper = max(y + item_height / 2 for _, y, _, item_height in boxes)
    lower = max(-y + item_height / 2 for _, y, _, item_height in boxes)
    scale = min(
        1.0, width * 0.475 / max(1.0, horizontal),
        top / max(1.0, upper), bottom / max(1.0, lower),
    )
    if scale >= 1.0:
        return step

    LOGGER.info(
        "Fitting task %s/%s to %.0fx%.0f at %.3f scale",
        step.task_id, step.step_id, width, height, scale,
    )
    fitted_items = []
    for item in step.items:
        x, y = item.position_px
        position = (x * scale, y * scale)
        stimulus = item_stimuli[item.item_id]
        size = item.size_px
        stimulus.pos = position
        if item.image_path is not None or item.shape is not None:
            width_px, height_px = size if size is not None else stimulus.size
            size = (width_px * scale, height_px * scale)
            stimulus.size = size
            if item.shape is not None:
                stimulus.lineWidth = item.line_width_px * scale
        else:
            if size is not None:
                size = (size[0] * scale, size[1] * scale)
            stimulus.height = item.text_height_px * scale
            wrap_width = getattr(stimulus, "wrapWidth", None)
            if wrap_width is not None:
                stimulus.wrapWidth = float(wrap_width) * scale
        fitted_items.append(replace(
            item, position_px=position, size_px=size,
            text_height_px=item.text_height_px * scale,
            line_width_px=item.line_width_px * scale,
        ))
    if prompt_position is not None and prompt_properties is not None:
        return replace(
            step, items=tuple(fitted_items),
            prompt_position_px=(prompt_position[0] * scale, prompt_position[1] * scale),
            prompt_height_px=float(prompt_properties["height"]) * scale,
            prompt_width_px=float(prompt_properties["wrapWidth"]) * scale,
        )
    return replace(step, items=tuple(fitted_items))


def _task_item_bounds(
    item: ResolvedTaskItem, stimulus: Any,
) -> tuple[float, float, float, float]:
    x, y = item.position_px
    if item.image_path is not None or item.shape is not None:
        width, height = item.size_px if item.size_px is not None else stimulus.size
        stroke = item.line_width_px if item.shape is not None else 0.0
        return x, y, width + stroke, height + stroke
    metrics = getattr(stimulus, "boundingBox", None)
    if metrics is None:
        width, height = _item_hitbox(item)
    else:
        width, height = metrics
        x += _text_content_offset_x(stimulus, item.text_alignment)
    return x, y, width, height


def _task_body_properties(window: Any, step: ResolvedTaskStep, body: str) -> dict[str, Any]:
    height = _window_height(window)
    return dict(
        text=body, font=step.font_family, units="pix", color="white", autoLog=False,
        height=step.prompt_height_px or max(22.0, height * 0.031),
        pos=step.prompt_position_px or (0, height * 0.27),
        wrapWidth=step.prompt_width_px or _window_width(window) * 0.9,
    )


def _draw_step(
    *,
    visual: Any,
    window: Any,
    step: ResolvedTaskStep,
    item_stimuli: dict[str, Any],
    selected_item_ids: list[str],
    response_text: str,
    validation_message: str | None,
    text_box: Any | None = None,
    screen_stimuli: _TaskScreenStimuli | None = None,
) -> None:
    drawables = screen_stimuli if screen_stimuli is not None else _TaskScreenStimuli(visual, window)
    window_height = _window_height(window)
    exact_primary_text = None
    if step.prompt_position_px is not None:
        exact_primary_text = step.prompt or step.body or step.heading
    if step.heading and exact_primary_text != step.heading:
        drawables.draw(
            "heading", "TextStim",
            text=step.heading,
            font=step.font_family,
            units="pix",
            height=max(28.0, window_height * 0.042),
            pos=(0, window_height * 0.38),
            wrapWidth=_window_width(window) * 0.88,
            color="white",
            autoLog=False,
        )
    body = exact_primary_text or step.body or step.prompt
    if body:
        drawables.draw("body", "TextStim", **_task_body_properties(window, step, body))
    if (
        exact_primary_text is not None
        and step.prompt
        and step.body
        and step.prompt != step.body
    ):
        drawables.draw(
            "secondary-body", "TextStim",
            text=step.body,
            font=step.font_family,
            units="pix",
            height=max(20.0, window_height * 0.027),
            pos=(0, window_height * 0.29),
            wrapWidth=_window_width(window) * 0.9,
            color="white",
            autoLog=False,
        )
    if (
        step.prompt
        and step.body
        and exact_primary_text is None
        and step.prompt != step.body
    ):
        drawables.draw(
            "secondary-prompt", "TextStim",
            text=step.prompt,
            font=step.font_family,
            units="pix",
            height=step.prompt_height_px or max(22.0, window_height * 0.031),
            pos=(0, window_height * 0.18),
            wrapWidth=_window_width(window) * 0.9,
            color="white",
            autoLog=False,
        )
    for item in step.items:
        item_stimuli[item.item_id].draw()
        if item.item_id in selected_item_ids:
            drawables.draw(
                f"selected:{item.item_id}", "TextStim",
                text="[selected]",
                font=step.font_family,
                units="pix",
                height=max(16.0, item.text_height_px * 0.55),
                pos=(
                    item.position_px[0],
                    item.position_px[1] - (_item_hitbox(item)[1] / 2.0) - 14.0,
                ),
                color="white",
                autoLog=False,
            )
    if text_box is not None:
        text_box.draw()
    elif step.response_kind in _TEXT_RESPONSE_KINDS:
        display_value = response_text
        if step.response_kind == "numeric" and not display_value:
            display_value = "Enter a number"
        elif not display_value:
            display_value = "Type your response"
        drawables.draw(
            "response", "TextStim",
            text=display_value,
            font=step.font_family,
            units="pix",
            height=max(22.0, window_height * 0.03),
            pos=(0, -window_height * 0.14),
            wrapWidth=_window_width(window) * 0.82,
            color="white",
            autoLog=False,
        )
    if _has_submit_control(step):
        button_width, button_height = _text_submit_size(window)
        drawables.draw(
            "submit-button", "Rect",
            units="pix",
            width=button_width,
            height=button_height,
            pos=_text_submit_position(window),
            lineColor="white",
            fillColor=None,
            autoLog=False,
        )
        drawables.draw(
            "submit-label", "TextStim",
            text=step.submit_label,
            font=step.font_family,
            units="pix",
            height=max(20.0, window_height * 0.027),
            pos=_text_submit_position(window),
            color="white",
            autoLog=False,
        )
    footer = _footer_text(step) if step.show_footer else ""
    if validation_message:
        footer = f"{validation_message}\n{footer}"
    if footer:
        drawables.draw(
            "footer", "TextStim",
            text=footer,
            font=step.font_family,
            units="pix",
            height=max(16.0, window_height * 0.022),
            pos=(0, -window_height * 0.42),
            wrapWidth=_window_width(window) * 0.9,
            color="white",
            autoLog=False,
        )


def _handle_keys(
    *,
    keyboard: Any,
    step: ResolvedTaskStep,
    response_text: str,
    selected_item_ids: list[str],
    native_text_input: bool = False,
    passive_key_list: list[str] | None = None,
) -> _KeyResult:
    text_input = step.response_kind in _TEXT_RESPONSE_KINDS
    key_list = passive_key_list
    if key_list is None and not text_input:
        key_list = _key_list_for_step(step)
    keys = keyboard.getKeys(keyList=key_list, waitRelease=False, clear=True)
    submitted_key: str | None = None
    response_key: str | None = None
    key_rt: float | None = None
    key_duration: float | None = None
    for key in keys:
        key_name = str(getattr(key, "name", key)).lower()
        if key_name == "escape":
            return {
                "aborted": True,
                "submitted_key": None,
                "response_key": None,
                "key_rt": None,
                "key_duration": None,
                "response_text": response_text,
            }
        if text_input:
            if key_name in {"return", "enter", step.submit_key.lower()}:
                if not (native_text_input and step.response_kind == "long_text"):
                    submitted_key = key_name
                    key_rt = _optional_float(getattr(key, "rt", None))
                    key_duration = _optional_float(getattr(key, "duration", None))
                continue
            if native_text_input:
                continue
            response_text = _updated_text(
                response_text,
                key_name,
                maximum_length=step.maximum_text_length,
            )
            continue
        if step.response_kind == "raw_key" and key_name in step.allowed_keys:
            submitted_key = key_name
            key_rt = _optional_float(getattr(key, "rt", None))
            key_duration = _optional_float(getattr(key, "duration", None))
            continue
        continue_keys = step.allowed_keys or (step.continue_key,)
        if (
            step.response_kind in {"continue", "none"}
            and not (step.response_kind == "none" and step.duration_s is not None)
            and key_name in continue_keys
        ):
            submitted_key = key_name
            key_rt = _optional_float(getattr(key, "rt", None))
            key_duration = _optional_float(getattr(key, "duration", None))
            continue
        if step.response_kind in _CHOICE_RESPONSE_KINDS and key_name in step.allowed_keys:
            response_key = key_name
            key_rt = _optional_float(getattr(key, "rt", None))
            key_duration = _optional_float(getattr(key, "duration", None))
            continue
        if step.response_kind == "multiple_choice" and key_name == step.submit_key:
            submitted_key = key_name
            key_rt = _optional_float(getattr(key, "rt", None))
            key_duration = _optional_float(getattr(key, "duration", None))
            continue
        if (
            step.response_kind in _CHOICE_RESPONSE_KINDS
            and step.submission_mode == "explicit"
            and key_name == step.submit_key
        ):
            submitted_key = key_name
            key_rt = _optional_float(getattr(key, "rt", None))
            key_duration = _optional_float(getattr(key, "duration", None))
    return {
        "aborted": False,
        "submitted_key": submitted_key,
        "response_key": response_key,
        "key_rt": key_rt,
        "key_duration": key_duration,
        "response_text": response_text,
    }


def _completed_input(
    step: ResolvedTaskStep,
    *,
    key: str,
    selected_item_ids: list[str],
    response_text: str,
    reaction_time_s: float,
    displayed_item_ids: tuple[str, ...],
) -> TaskEngineInput | None:
    if step.response_kind in {"continue", "none", "raw_key"}:
        return _task_input(
            step,
            key=key,
            reaction_time_s=reaction_time_s,
            displayed_item_ids=displayed_item_ids,
        )
    if step.response_kind in _CHOICE_RESPONSE_KINDS:
        if not _selection_count_is_valid(step, selected_item_ids):
            return None
        return _task_input(
            step,
            key=key,
            selected_item_ids=tuple(selected_item_ids),
            reaction_time_s=reaction_time_s,
            displayed_item_ids=displayed_item_ids,
        )
    if step.response_kind in {"short_text", "long_text"}:
        if step.required and not response_text.strip():
            return None
        return _task_input(
            step,
            key=key,
            text_value=response_text,
            reaction_time_s=reaction_time_s,
            displayed_item_ids=displayed_item_ids,
        )
    if step.response_kind == "numeric":
        if not response_text.strip() and not step.required:
            return _task_input(
                step,
                key=key,
                reaction_time_s=reaction_time_s,
                displayed_item_ids=displayed_item_ids,
            )
        try:
            numeric_value = float(response_text)
        except ValueError:
            return None
        if not isfinite(numeric_value):
            return None
        if step.numeric_minimum is not None and numeric_value < step.numeric_minimum:
            return None
        if step.numeric_maximum is not None and numeric_value > step.numeric_maximum:
            return None
        if (
            step.numeric_step is not None
            and step.numeric_minimum is not None
            and not numeric_step_aligned(
                numeric_value,
                minimum=step.numeric_minimum,
                step=step.numeric_step,
            )
        ):
            return None
        return _task_input(
            step,
            key=key,
            text_value=response_text,
            numeric_value=numeric_value,
            reaction_time_s=reaction_time_s,
            displayed_item_ids=displayed_item_ids,
        )
    return None


def _task_input(
    step: ResolvedTaskStep,
    *,
    aborted: bool = False,
    timed_out: bool = False,
    key: str | None = None,
    selected_item_ids: tuple[str, ...] = (),
    text_value: str | None = None,
    numeric_value: float | None = None,
    mouse_position_px: tuple[float, float] | None = None,
    mouse_button: int | None = None,
    reaction_time_s: float | None = None,
    key_reaction_time_s: float | None = None,
    key_duration_s: float | None = None,
    displayed_item_ids: tuple[str, ...] = (),
) -> TaskEngineInput:
    return TaskEngineInput(
        aborted=aborted,
        timed_out=timed_out,
        key=key,
        selected_item_ids=selected_item_ids,
        text_value=text_value,
        numeric_value=numeric_value,
        mouse_position_px=mouse_position_px,
        mouse_button=mouse_button,
        reaction_time_s=reaction_time_s,
        key_reaction_time_s=key_reaction_time_s,
        key_duration_s=key_duration_s,
        displayed_item_ids=displayed_item_ids,
    )


def _new_mouse_click(mouse: Any, previous_buttons: tuple[int, ...]) -> _MouseClick:
    buttons = tuple(int(value) for value in mouse.getPressed())
    button: int | None = None
    if buttons != previous_buttons:
        button = next(
            (index for index, value in enumerate(buttons) if value and not previous_buttons[index]),
            None,
        )
    raw_position = mouse.getPos()
    position = (float(raw_position[0]), float(raw_position[1]))
    return {"buttons": buttons, "button": button, "position": position}


def _optional_float(value: Any) -> float | None:
    if value is None:
        return None
    return float(value)


def _item_at_position(
    items: tuple[ResolvedTaskItem, ...],
    *,
    stimuli: dict[str, Any] | None = None,
    x: float,
    y: float,
) -> ResolvedTaskItem | None:
    for item in reversed(items):
        if not item.selectable:
            continue
        stimulus = (stimuli or {}).get(item.item_id)
        contains = getattr(stimulus, "contains", None)
        if callable(contains):
            hit_x = x
            if item.image_path is None and item.shape is None:
                hit_x -= _text_content_offset_x(stimulus, item.text_alignment)
            try:
                if bool(contains((hit_x, y), units="pix")):
                    return item
                continue
            except TypeError:
                if bool(contains((hit_x, y))):
                    return item
                continue
        width, height = _item_hitbox(item)
        if (
            abs(x - item.position_px[0]) <= width / 2.0
            and abs(y - item.position_px[1]) <= height / 2.0
        ):
            return item
    return None


def _text_content_offset_x(stimulus: Any, alignment: str) -> float:
    """Locate the center of rendered TextStim content within its wrapping frame.

    PsychoPy centers ``contains`` on the content width, while Pyglet positions
    left/right aligned glyphs within the center-anchored wrapping frame. It also
    left-aligns overflowing lines.
    """
    bounding_box = getattr(stimulus, "boundingBox", None)
    wrapping_width = getattr(stimulus, "_wrapWidthPix", None)
    if alignment == "center" and (bounding_box is None or wrapping_width is None):
        return 0.0
    if bounding_box is None or wrapping_width is None:
        raise RuntimeError("Aligned text hit-testing requires rendered wrapping-frame metrics.")
    content_width = float(bounding_box[0])
    frame_width = float(wrapping_width)
    if not isfinite(content_width) or not isfinite(frame_width) or frame_width <= 0:
        raise RuntimeError("Text hit-testing requires finite, positive wrapping-frame metrics.")
    if alignment == "center" and content_width <= frame_width:
        return 0.0
    content_left = -(frame_width // 2.0)
    # Pyglet left-aligns an overflowing line regardless of the requested alignment.
    if alignment == "right" and content_width <= frame_width:
        content_left += frame_width - content_width
    return content_left + content_width / 2.0


def _point_in_box(
    point: tuple[float, float],
    *,
    box_position: tuple[float, float],
    size: tuple[float, float],
) -> bool:
    return (
        abs(point[0] - box_position[0]) <= size[0] / 2.0
        and abs(point[1] - box_position[1]) <= size[1] / 2.0
    )


def _has_submit_control(step: ResolvedTaskStep) -> bool:
    return step.response_kind in _EDITABLE_TEXT_RESPONSE_KINDS or (
        step.response_kind in _CHOICE_RESPONSE_KINDS and step.submission_mode == "explicit"
    )


def _text_submit_position(window: Any) -> tuple[float, float]:
    return (0.0, -_window_height(window) * 0.32)


def _text_submit_size(window: Any) -> tuple[float, float]:
    return (_window_width(window) * 0.14, _window_height(window) * 0.07)


def _item_hitbox(item: ResolvedTaskItem) -> tuple[float, float]:
    if item.size_px is not None:
        return (max(1.0, item.size_px[0]), max(1.0, item.size_px[1]))
    text_width = max(item.text_height_px * 2.0, len(item.text or "") * item.text_height_px * 0.65)
    return (text_width, item.text_height_px * 1.8)


def _toggle_selection(selected_item_ids: list[str], item_id: str) -> None:
    if item_id in selected_item_ids:
        selected_item_ids.remove(item_id)
    else:
        selected_item_ids.append(item_id)


def _selection_count_is_valid(step: ResolvedTaskStep, selected_item_ids: list[str]) -> bool:
    if len(selected_item_ids) < step.minimum_selections:
        return False
    return step.maximum_selections is None or len(selected_item_ids) <= step.maximum_selections


def _validation_message(
    step: ResolvedTaskStep,
    selected_item_ids: list[str],
    response_text: str,
) -> str:
    if step.response_kind == "multiple_choice":
        if len(selected_item_ids) < step.minimum_selections:
            return f"Select at least {step.minimum_selections} option(s)."
        if step.maximum_selections is not None:
            return f"Select no more than {step.maximum_selections} option(s)."
    if step.response_kind == "numeric":
        try:
            numeric_value = float(response_text)
        except ValueError:
            return "Enter a valid number."
        if not isfinite(numeric_value):
            return "Enter a valid number."
        if step.numeric_minimum is not None and numeric_value < step.numeric_minimum:
            return f"Enter a value of at least {step.numeric_minimum:g}."
        if step.numeric_maximum is not None and numeric_value > step.numeric_maximum:
            return f"Enter a value no greater than {step.numeric_maximum:g}."
        if (
            step.numeric_step is not None
            and step.numeric_minimum is not None
            and not numeric_step_aligned(
                numeric_value,
                minimum=step.numeric_minimum,
                step=step.numeric_step,
            )
        ):
            return f"Enter a value in increments of {step.numeric_step:g}."
    return "A response is required."


def _key_list_for_step(step: ResolvedTaskStep) -> list[str]:
    keys = {"escape"}
    if step.duration_s is not None and step.response_kind == "none":
        return sorted(keys)
    if step.response_kind == "raw_key":
        keys.update(step.allowed_keys)
    elif step.response_kind in {"continue", "none"}:
        keys.update(step.allowed_keys or (step.continue_key,))
    elif step.response_kind in _CHOICE_RESPONSE_KINDS:
        keys.update(step.allowed_keys)
        if step.submission_mode == "explicit":
            keys.add(step.submit_key)
    return sorted(keys)


def _updated_text(value: str, key_name: str, *, maximum_length: int) -> str:
    if key_name == "backspace":
        return value[:-1]
    if key_name == "space":
        return value + " " if len(value) < maximum_length else value
    if key_name in {"tab", "escape", "return", "enter", "left", "right", "up", "down"}:
        return value
    normalized = _text_for_key(key_name)
    if normalized is None or len(value) >= maximum_length:
        return value
    return value + normalized


def _text_for_key(key_name: str) -> str | None:
    replacements = {
        "comma": ",",
        "period": ".",
        "minus": "-",
        "slash": "/",
        "apostrophe": "'",
        "semicolon": ";",
        "equal": "=",
        "num_decimal": ".",
        "num_subtract": "-",
    }
    if key_name in replacements:
        return replacements[key_name]
    if key_name.startswith("num_") and key_name[4:].isdigit():
        return key_name[4:]
    if len(key_name) == 1 and key_name.isprintable():
        return key_name
    return None


def _footer_text(step: ResolvedTaskStep) -> str:
    if step.duration_s is not None and step.response_kind == "none":
        return "Press Escape to abort."
    if step.response_kind in {"continue", "none"} and step.duration_s is None:
        continue_keys = step.allowed_keys or (step.continue_key,)
        key_text = ", ".join(key.title() for key in continue_keys)
        return f"Press {key_text} to continue. Press Escape to abort."
    if step.response_kind == "raw_key":
        keys = ", ".join(key.title() for key in step.allowed_keys)
        return f"Respond with {keys}. Press Escape to abort."
    if step.response_kind == "multiple_choice":
        if step.submission_mode == "immediate":
            return "Select the requested option(s). Press Escape to abort."
        return f"Select option(s), then press {step.submit_key.title()}. Press Escape to abort."
    if step.response_kind == "long_text":
        return f"Type your response, then select {step.submit_label}. Press Escape to abort."
    if step.response_kind == "short_text":
        return (
            f"Type your response, then press Enter or select {step.submit_label}. "
            "Press Escape to abort."
        )
    if step.response_kind in _TEXT_RESPONSE_KINDS:
        return f"Type your response, then press {step.submit_key.title()}. Press Escape to abort."
    if step.response_kind in _CHOICE_RESPONSE_KINDS:
        if step.submission_mode == "explicit":
            return f"Select an option, then press {step.submit_key.title()}. Press Escape to abort."
        return "Select an option. Press Escape to abort."
    return "Press Escape to abort."


def _window_width(window: Any) -> float:
    size = getattr(window, "size", (1280, 720))
    return float(size[0])


def _window_height(window: Any) -> float:
    size = getattr(window, "size", (1280, 720))
    return float(size[1])
