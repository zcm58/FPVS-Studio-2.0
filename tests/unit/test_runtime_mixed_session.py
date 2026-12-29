"""One mixed visit keeps ordinary prompts, counting, recall and authored masking flow."""

from __future__ import annotations

import pytest
from openpyxl import load_workbook
from tests.unit.runtime_launcher_helpers import StubEngine
from tests.unit.test_compiler_mixed_session import _compile, mixed_project
from tests.unit.test_masking_runtime import _MaskingEngine, _rows
from tests.unit.test_runtime_launcher_flow import (
    _stable_native_display_mode as _stable_native_display_mode,
)

from fpvs_studio.core.backward_counting import (
    COUNTING_INTERVAL_STEP_ID,
    COUNTING_REPORT_STEP_ID,
)
from fpvs_studio.core.condition_modifiers import MEMORY_RECOGNITION_STEP_ID
from fpvs_studio.core.post_questions import (
    apply_post_questionnaire,
    make_post_questionnaire,
    make_yes_no_question,
)
from fpvs_studio.engines.base import TaskEngineInput
from fpvs_studio.runtime.condition_recovery import build_replacement_session_plan
from fpvs_studio.runtime.launcher import LaunchSettings, launch_session
from fpvs_studio.runtime.masking_report import (
    MASKING_SCENE_EVENTS_FILENAME,
    MASKING_TRIALS_V2_FILENAME,
)


class _MixedEngine(_MaskingEngine):
    def __init__(self, plan):
        super().__init__(plan)
        self.modules = {
            module.task_id: module
            for entry in plan.ordered_entries() for module in (*entry.pre_tasks, *entry.post_tasks)
        }

    def render_task_step(self, step, project_root):
        if step.step_id == COUNTING_INTERVAL_STEP_ID:
            self.events.append(step.step_id)
            return TaskEngineInput(reaction_time_s=step.duration_s)
        if step.step_id == COUNTING_REPORT_STEP_ID:
            self.events.append(step.step_id)
            spec = self.modules[step.task_id].backward_counting
            end = spec.start_number - spec.subtraction_step * 2
            return TaskEngineInput(numeric_value=end, text_value=str(end))
        if step.step_id == MEMORY_RECOGNITION_STEP_ID:
            self.events.append(step.step_id)
            targets = self.modules[step.task_id].image_memory.target_item_ids
            return TaskEngineInput(selected_item_ids=tuple(targets))
        return super().render_task_step(step, project_root)

    def run_condition(self, run_spec, project_root, **kwargs):
        if run_spec.scene_stream is not None:
            return super().run_condition(run_spec, project_root, **kwargs)
        self.events.append(run_spec.condition.condition_id)
        return StubEngine.run_condition(self, run_spec, project_root, **kwargs)

    def show_transition_screen(self, **kwargs):
        self.events.append("instructions")
        return super().show_transition_screen(**kwargs)


def _launch(root, plan, mode):
    engine = _MixedEngine(plan)
    result = launch_session(
        root, plan, participant_number="0", engine_factory=lambda: engine,
        launch_settings=LaunchSettings(
            engine_name="stub", serial_enabled=False, experiment_test_mode=True, export_mode=mode,
        ),
    )
    assert not result.aborted
    assert engine._captures["refresh_measurement_count"] == 1
    assert engine._captures["open_count"] == engine._captures["close_count"] == 1
    assert not engine._captures.get("block_breaks")
    return engine, result


@pytest.mark.parametrize("mode", ["full", "compact"])
def test_mixed_task_gates_visit_order_and_exports(mode, sample_project, sample_project_root):
    root = sample_project_root
    plan = _compile(mixed_project(sample_project, root), root)
    original = plan.model_dump_json()
    engine, result = _launch(root, plan, mode)
    assert plan.model_dump_json() == original
    assert result.completed_condition_count == 4
    assert [run.run_id for run in result.run_results] == [
        entry.run_id for entry in plan.ordered_entries()
    ]
    assert all(run.completed_frames == 120 for run in result.run_results)
    assert not engine._captures.get("completion_screens")
    gate, = engine._captures["transitions"]
    assert gate["body"].startswith("Look at the center.")
    assert engine.events[engine.events.index("easy") - 1] == "instructions"
    assert engine.events[:3] == ["counting-ready", "counting-interval", "counting-report"]
    memory = engine.events.index("memory")
    assert engine.events[memory - 1:memory + 2] == ["memory-study", "memory", "memory-recognition"]
    load = engine.events.index("counting")
    assert engine.events[load - 1:load + 2] == ["counting-ready", "counting", "counting-report"]
    assert engine.events[engine.events.index("prepare"):] == [
        "prepare", "masking-instructions", "masking-start-fixation", "stream",
        "masking-pas", "masking-identification", "masking-frequency",
        "masking-break", "masking-break-fixation", "masking-thanks",
    ]
    responses = [answer for run in result.run_results for answer in run.task_responses]
    assert next(a for a in responses if a.step_id == MEMORY_RECOGNITION_STEP_ID).score == 4
    reports = [a.backward_counting for a in responses if a.step_id == COUNTING_REPORT_STEP_ID]
    assert len(reports) == 2 and reports[-1].baseline_rate_ratio == pytest.approx(1)
    mask = plan.ordered_entries()[-1]
    trial, = _rows(root / "logs" / MASKING_TRIALS_V2_FILENAME)
    assert trial["run_id"] == mask.run_id and trial["correct"] == "True"
    events = _rows(root / "logs" / MASKING_SCENE_EVENTS_FILENAME)
    assert len(events) == len(mask.run_spec.scene_stream.events)
    assert {event["run_id"] for event in events} == {mask.run_id}
    output = root / "runs" / "P0_session01" if mode == "full" else root / "logs"
    assert {row["step_id"] for row in _rows(output / "task_responses.csv")} == {
        answer.step_id for answer in responses
    }
    workbook = load_workbook(root / "logs" / "participant_summary.xlsx", read_only=True)
    try:
        rows = iter(workbook["Task Answers"].values)
        header = next(rows)
        messages = {
            row[header.index("Step ID")]: row[header.index("Question")]
            for row in rows if row[header.index("Record Type")] == "Task activity"
        }
        for task in [*mask.pre_tasks, *mask.post_tasks]:
            for step in task.steps:
                if len(step.items) == 1 and step.items[0].text:
                    assert messages[step.step_id] == step.items[0].text
        assert messages["masking-start-fixation"] == "+"
    finally:
        workbook.close()


def test_recovering_ordinary_run_keeps_its_own_completion(sample_project, sample_project_root):
    root = sample_project_root
    plan = _compile(mixed_project(sample_project, root), root)
    original = plan.model_dump_json()
    ordinary = build_replacement_session_plan(plan, "easy")
    native = build_replacement_session_plan(plan, "mask")
    assert native.authored_task_flow
    assert not ordinary.authored_task_flow
    assert plan.model_dump_json() == original
    engine, result = _launch(root, ordinary, "compact")
    assert result.completed_condition_count == 1
    assert len(engine._captures["completion_screens"]) == 1
    assert not (root / "logs" / MASKING_TRIALS_V2_FILENAME).exists()


def test_mixed_recovery_keeps_only_selected_question_context(sample_project, sample_project_root):
    root = sample_project_root
    project = mixed_project(sample_project, root)
    question = make_yes_no_question("Did you see the picture?")
    module = make_post_questionnaire([question])
    plan = _compile(apply_post_questionnaire(project, module, ["easy"]), root)
    assert plan.schema_version == "1.9.0"
    for entry in plan.ordered_entries():
        retry = build_replacement_session_plan(plan, entry.condition_id)
        selected, = retry.ordered_entries()
        assert selected.run_spec == entry.run_spec
        assert selected.pre_tasks == entry.pre_tasks
        assert selected.post_tasks == entry.post_tasks
        assert bool(retry.authored_task_flow) == (entry.condition_id == "mask")
        assert (retry.schema_version == "1.9.0") == (entry.condition_id == "easy")
