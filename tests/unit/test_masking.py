"""Independent source-design invariants for masking compilation and task linkage."""

import json
from collections import Counter

import pytest
from PIL import Image
from tests.unit.studio_handoff_fixtures import legacy_config_payload

from fpvs_studio.core.compiler import CompileError, compile_run_spec, compile_session_plan
from fpvs_studio.core.compiler_limits import CompilationLimits, validate_compilation_workload
from fpvs_studio.core.compiler_masking import compile_masking_run
from fpvs_studio.core.condition_modifiers import assign_modifier
from fpvs_studio.core.enums import PresentationUnit, ProjectSchemaVersion
from fpvs_studio.core.masking import MaskingCatchTrialSettings, condition_masking
from fpvs_studio.core.masking_presets import apply_masking_timing_defaults, create_masking_modifier
from fpvs_studio.core.models import Condition, FixationTaskSettings, ProjectFile, ProjectMeta
from fpvs_studio.core.project_config import (
    ProjectConfigFile,
    create_project_from_config,
    export_project_config,
)
from fpvs_studio.core.run_spec import RunSpec
from fpvs_studio.core.scene_models import SceneVisual
from fpvs_studio.core.serialization import load_project_file, save_project_file
from fpvs_studio.core.session_plan import SessionPlan
from fpvs_studio.core.task_models import TaskBinding, TaskModule, TaskOccurrence, TaskStep
from fpvs_studio.core.validation import validate_display_refresh, validate_project
from fpvs_studio.runtime.masking_report import write_masking_plan_checkpoint
from fpvs_studio.runtime.preflight import PreflightError, preflight_session_plan


def masking_project(variants=("color", "number")):
    project = ProjectFile(
        meta=ProjectMeta(project_id="masking", name="Masking", template_id="fpvs_6hz_every5_v1")
    )
    for variant in variants:
        for index, soa in enumerate((1000 / 60, 50, 100)):
            identity = f"{variant}-{index + 1}"
            project.conditions.append(
                Condition(
                    condition_id=identity,
                    name=identity,
                    base_stimulus_set_id="modifier-owned-base",
                    oddball_stimulus_set_id="modifier-owned-target",
                    sequence_count=1,
                    order_index=len(project.conditions),
                    trigger_code=len(project.conditions) + 1,
                )
            )
            project = assign_modifier(
                project,
                create_masking_modifier(
                    variant=variant,
                    modifier_id=identity,
                    soa_ms=soa,
                ),
                [identity],
            )
    return apply_masking_timing_defaults(project)


class ValidationEngine:
    def render_task_step(self, step, project_root):
        raise AssertionError("Preflight must not render participant tasks.")

    def validate_run_spec(self, run_spec):
        return validate_display_refresh(run_spec.display.refresh_hz, base_hz=5, oddball_every_n=5)


def test_masking_rejects_a_fixation_window_instead_of_ignoring_it(tmp_path):
    project = masking_project()
    project.settings.fixation_task = FixationTaskSettings(
        changes_per_sequence=1,
        target_onset_window={"earliest_seconds_before_end": 10, "latest_seconds_before_end": 3},
    )
    with pytest.raises(CompileError, match="Masking does not support a fixation target onset"):
        compile_run_spec(project, project_root=tmp_path, refresh_hz=60,
                         condition_id=project.conditions[0].condition_id)


def test_masking_randomizes_whole_variant_blocks_across_seeds(tmp_path):
    project = masking_project()
    orders = set()
    for seed in range(6):
        plan = compile_session_plan(project, project_root=tmp_path, refresh_hz=60, random_seed=seed)
        order = []
        for block in plan.blocks:
            variants = {entry.condition_id.split("-")[0] for entry in block.entries}
            assert len(variants) == 1
            order.append(next(iter(variants)))
            for start in (0, 3, 6):
                assert {entry.run_spec.scene_stream.soa_frames
                        for entry in block.entries[start:start + 3]} == {1, 3, 6}
        orders.add(tuple(order))
    assert orders == {("color", "number"), ("number", "color")}


def test_revised_middle_soa_is_two_frames_and_targets_vary_between_trials(tmp_path):
    project = masking_project()
    for modifier in project.condition_modifiers:
        if modifier.masking.soa_ms == 50:
            modifier.masking.soa_ms = 1000 / 30
    targets = {"color": set(), "number": set()}
    for seed in range(8):
        plan = compile_session_plan(project, project_root=tmp_path, refresh_hz=60, random_seed=seed)
        for block in plan.blocks:
            assert {entry.run_spec.scene_stream.soa_frames for entry in block.entries} == {1, 2, 6}
            for entry in block.entries:
                variant = entry.condition_id.split("-")[0]
                targets[variant].add(entry.run_spec.scene_stream.target_id)
    assert all(len(values) == 4 for values in targets.values())


def test_nominal_source_frames_questions_and_independent_triplet_randomization(tmp_path):
    project = masking_project()
    report = validate_project(project, refresh_hz=60)
    assert not [issue for issue in report.issues if issue.severity.value == "error"]
    plan = compile_session_plan(project, project_root=tmp_path, refresh_hz=60, random_seed=124)
    assert plan.authored_task_flow is True
    assert len(plan.blocks) == 2
    assert plan.total_runs == 18
    preflight_session_plan(
        tmp_path, plan, engine=ValidationEngine(), runtime_options={"strict_timing": False}
    )
    for block in plan.blocks:
        variant = block.entries[0].condition_id.split("-")[0]
        assert len(block.entries) == 9
        for start in (0, 3, 6):
            assert {
                entry.run_spec.scene_stream.soa_frames for entry in block.entries[start : start + 3]
            } == {1, 3, 6}
        assert [len(entry.pre_tasks) for entry in block.entries] == [1] * 9
        assert [len(entry.post_tasks) for entry in block.entries] == [1] * 8 + [2]
        previous_base = None
        for entry in block.entries:
            run, scene = entry.run_spec, entry.run_spec.scene_stream
            assert not entry.show_condition_start_gate
            assert run.display.total_frames == 2400
            assert run.condition.total_stimuli == 200
            assert [(event.frame_index, event.code) for event in run.trigger_events] == [
                (0, int(entry.condition_id.split("-")[1]) + (0 if variant == "color" else 3))
            ]
            roles = Counter(event.role for event in scene.events)
            assert roles["base"] == 160 and roles["target"] == roles["mask"] == 40
            assert roles["fixation"] == 1
            bases = [event for event in scene.events if event.role in {"base", "mask"}]
            for index, event in enumerate(bases):
                assert event.start_frame == 12 * index + scene.soa_frames
                assert event.duration_frames == 6
                if variant == "number":
                    assert event.visual_id != previous_base
                previous_base = event.visual_id
            targets = [event for event in scene.events if event.role == "target"]
            assert [event.start_frame for event in targets] == list(range(48, 2400, 60))
            assert all(
                event.duration_frames == 1 and event.visual_id == scene.target_id
                for event in targets
            )
            question = entry.post_tasks[0].steps[1]
            assert {item.item_id for item in question.items if item.correct} == {scene.target_id}
            assert [step.step_id for step in entry.post_tasks[0].steps] == [
                "masking-pas",
                "masking-identification",
                "masking-frequency",
                "masking-break",
            ] + (["masking-break-fixation"] if entry is block.entries[-1] else [])
    assert plan == compile_session_plan(
        project, project_root=tmp_path, refresh_hz=60, random_seed=124
    )


@pytest.mark.parametrize("random_seed", [7, 124])
def test_nine_condition_markers_survive_shuffled_repeats_and_exports(tmp_path, random_seed):
    project = masking_project(("color", "faces", "number"))
    expected_codes = {
        f"{variant}-{soa_index + 1}": variant_index * 3 + soa_index + 1
        for variant_index, variant in enumerate(("color", "faces", "number"))
        for soa_index in range(3)
    }
    for condition in project.conditions:
        condition.trigger_code = expected_codes[condition.condition_id]
    for modifier in project.condition_modifiers:
        settings = modifier.masking
        if settings.variant != "faces":
            continue
        visuals = []
        for index, identity in enumerate(("object-a", "object-b", "face")):
            relative = f"stimuli/task-assets/{modifier.pre_task_ids[0]}/{identity}.png"
            path = tmp_path / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (12, 10), color=(40 + 50 * index, 60, 20)).save(path)
            visuals.append(SceneVisual(
                kind="image", visual_id=identity, image_path=relative,
                units="deg", size=(5, 5),
            ))
        settings.base_visuals = visuals[:2]
        settings.target_visuals = visuals[2:]
        settings.target_answers = {"face": "angry"}

    plan = compile_session_plan(
        project, project_root=tmp_path, refresh_hz=60, random_seed=random_seed,
    )
    preflight_session_plan(
        tmp_path, plan, engine=ValidationEngine(), runtime_options={"strict_timing": False},
    )
    assert plan.total_runs == 27
    assert Counter(entry.run_spec.condition.trigger_code for entry in plan.ordered_entries()) == {
        code: 3 for code in range(1, 10)
    }
    for block in plan.blocks:
        first_code = expected_codes[block.entries[0].condition_id]
        group_start = 3 * ((first_code - 1) // 3) + 1
        expected_group_codes = set(range(group_start, group_start + 3))
        for start in (0, 3, 6):
            assert {
                entry.run_spec.condition.trigger_code for entry in block.entries[start:start + 3]
            } == expected_group_codes
        for entry in block.entries:
            expected = expected_codes[entry.condition_id]
            assert entry.run_spec.condition.trigger_code == expected
            assert entry.run_spec.scene_stream.soa_frames == (1, 3, 6)[(expected - 1) % 3]
            assert [
                (event.frame_index, event.code, event.label)
                for event in entry.run_spec.trigger_events
            ] == [(0, expected, "condition_start")]

    config = export_project_config(project, tmp_path)
    assert {condition.condition_id: condition.trigger_code for condition in config.conditions} == (
        expected_codes
    )
    assert config.toolbox.event_map == expected_codes
    checkpoint = write_masking_plan_checkpoint(
        tmp_path, plan, participant_number="synthetic", participant_session_number=1,
    )
    assert checkpoint is not None
    saved = json.loads(checkpoint.read_text(encoding="utf-8"))["session_plan"]
    for block in saved["blocks"]:
        for entry in block["entries"]:
            expected = expected_codes[entry["condition_id"]]
            assert entry["run_spec"]["condition"]["trigger_code"] == expected
            assert entry["run_spec"]["trigger_events"] == [
                {"frame_index": 0, "code": expected, "label": "condition_start"},
            ]


def test_inter_run_fixation_moves_only_in_compiled_plan_preserving_visual_order(tmp_path):
    project = masking_project(("color",))
    for module in project.task_modules:
        for step in module.steps:
            if step.step_id == "masking-break-fixation":
                step.duration_seconds = 3.25
                step.items[0].height = 0.035
    authored = project.model_dump()
    plan = compile_session_plan(project, project_root=tmp_path, refresh_hz=60, random_seed=5)
    entries = plan.blocks[0].entries
    visual_order = []
    for entry in entries:
        visual_order.extend(step.step_id for task in entry.pre_tasks for step in task.steps)
        visual_order.append("stream")
        visual_order.extend(step.step_id for task in entry.post_tasks for step in task.steps)
    assert visual_order[:3] == ["masking-instructions", "masking-start-fixation", "stream"]
    for stream_index in [index for index, item in enumerate(visual_order) if item == "stream"][1:]:
        assert visual_order[stream_index - 2:stream_index] == [
            "masking-break", "masking-break-fixation",
        ]
    assert visual_order[-3:] == ["masking-break", "masking-break-fixation", "masking-thanks"]
    for previous, current in zip(entries, entries[1:], strict=False):
        moved = current.pre_tasks[0]
        assert moved.phase.value == "pre_condition"
        assert moved.task_id == previous.post_tasks[-1].task_id
        assert moved.modifier == previous.post_tasks[-1].modifier
        assert moved.steps[0].duration_seconds == 3.25
        assert moved.steps[0].items[0].height == 0.035
    assert project.model_dump() == authored


@pytest.mark.parametrize("customization", ["repeat", "reorder"])
def test_incompatible_masking_fixation_relocation_is_rejected(tmp_path, customization):
    project = masking_project(("color",))
    for module in project.task_modules:
        if any(step.step_id == "masking-break-fixation" for step in module.steps):
            if customization == "repeat":
                module.repeat_count = 2
            else:
                module.steps[-2:] = reversed(module.steps[-2:])
    with pytest.raises(CompileError, match="final, timed non-response screen"):
        compile_session_plan(project, project_root=tmp_path, refresh_hz=60, random_seed=5)


def test_exact_palette_and_source_geometry():
    color = create_masking_modifier().modifier.masking
    for visual in [*color.base_visuals, *color.target_visuals, *color.mask_visuals]:
        assert visual.units == "deg"
        assert visual.size == (5, 5)
    assert color.target_visuals[0].rgb == (0.97, 0.36, 0.37)
    assert color.target_visuals[0].line_rgb == color.target_visuals[0].rgb
    assert color.target_visuals[0].edges is None
    assert color.fixation_visual.font == "Open Sans"
    number = create_masking_modifier(variant="number").modifier.masking
    assert [visual.text for visual in number.base_visuals] == list("CEFHKMNPRTVWXA")
    assert all(visual.font == "Arial Black" for visual in number.base_visuals)
    assert number.base_overlays[0].position == (0, -0.5)
    assert number.base_overlays[0].rgb == (0.4, 0.4, 0.4)


@pytest.mark.parametrize("variant", ["color", "faces", "number"])
def test_source_implicit_text_wrapping_is_explicit_before_pixel_conversion(variant):
    definition = create_masking_modifier(variant=variant)
    for task in definition.task_modules:
        for step in task.steps:
            for item in step.items:
                if item.modality.value == "text":
                    expected = 1 if item.unit == PresentationUnit.WINDOW_HEIGHT_FRACTION else 15
                    assert item.width == expected


def test_rejects_unrepresentable_refresh_missing_sources_and_old_schema(tmp_path):
    project = masking_project(("color",))
    with pytest.raises(CompileError, match="whole frames"):
        compile_run_spec(project, refresh_hz=144, condition_id="color-1", project_root=tmp_path)
    project.condition_modifiers[0].masking.base_visuals = []
    with pytest.raises(CompileError, match="nonempty"):
        compile_run_spec(project, refresh_hz=60, condition_id="color-1", project_root=tmp_path)
    payload = masking_project().model_dump()
    payload["schema_version"] = "1.6.0"
    with pytest.raises(ValueError, match="1.7.0"):
        ProjectFile.model_validate(payload)


def test_roundtrip_and_preflight_reject_changed_mask_onset(tmp_path):
    project = masking_project(("color",))
    path = tmp_path / "project.json"
    save_project_file(project, path)
    assert load_project_file(path) == project
    plan = compile_session_plan(project, project_root=tmp_path, refresh_hz=60, random_seed=5)
    scene = plan.blocks[0].entries[0].run_spec.scene_stream
    next(event for event in scene.events if event.role == "mask").start_frame += 1
    with pytest.raises(PreflightError, match="windows"):
        preflight_session_plan(
            tmp_path, plan, engine=ValidationEngine(), runtime_options={"strict_timing": False}
        )


def catch_project():
    project = masking_project(("color", "faces", "number"))
    project.schema_version = ProjectSchemaVersion.V1_8
    for index, condition in enumerate(project.conditions):
        condition.trigger_code = index + 1
        condition.oddball_cycle_repeats_per_sequence = 1
    for modifier in project.condition_modifiers:
        settings = modifier.masking
        settings.catch_trial = MaskingCatchTrialSettings(
            trigger_code={"color": 10, "faces": 11, "number": 12}[settings.variant],
        )
        if settings.variant == "faces":
            settings.base_visuals = [SceneVisual(
                kind="rectangle", visual_id="object", units="deg", size=(5, 5),
            )]
            settings.target_visuals = [SceneVisual(
                kind="rectangle", visual_id="angry", units="deg", size=(5, 5),
            )]
            settings.target_answers = {"angry": "angry"}
    return project


def test_bundle_workload_counts_automatic_catches_and_preserves_masking(tmp_path):
    project = catch_project()
    with pytest.raises(CompileError, match="session entries limit"):
        validate_compilation_workload(
            project, project.conditions, refresh_hz=60,
            limits=CompilationLimits(max_session_entries=29),
        )
    ordinary = compile_session_plan(project, project_root=tmp_path, refresh_hz=60, random_seed=42)
    bounded = compile_session_plan(
        project, project_root=tmp_path, refresh_hz=60, random_seed=42,
        limits=CompilationLimits(),
    )
    assert bounded.model_dump() == ordinary.model_dump()
    assert bounded.total_runs == 30


def test_bundle_workload_counts_explicit_catch_once_per_group(tmp_path):
    from fpvs_studio.core.masking import add_masking_catch_condition

    project = masking_project(("number",))
    project, _ = add_masking_catch_condition(project, project.conditions[0].condition_id)
    expected = 3 * project.settings.session.block_count + 1
    with pytest.raises(CompileError, match="session entries limit"):
        validate_compilation_workload(
            project, project.conditions, refresh_hz=60,
            limits=CompilationLimits(max_session_entries=expected - 1),
        )
    assert compile_session_plan(
        project, project_root=tmp_path, refresh_hz=60,
        limits=CompilationLimits(max_session_entries=expected),
    ).total_runs == expected
    project.settings.session.block_count = 1_000_000_000
    catch = next(item for item in project.conditions if item.masking_catch)
    with pytest.raises(CompileError, match="session repetitions limit"):
        validate_compilation_workload(
            project, [catch], refresh_hz=60, limits=CompilationLimits(),
        )


def test_bundle_workload_counts_masking_decorations_before_scene_allocation():
    project = masking_project(("number",))
    project.conditions[0].oddball_cycle_repeats_per_sequence = 100
    settings = condition_masking(project, project.conditions[0])
    assert settings is not None
    # 500 stream slots and 100 targets fit 1,000 events; two decorations per slot do not.
    settings.base_overlays *= 2
    assert len(settings.base_overlays) == 2
    with pytest.raises(CompileError, match="events per run limit"):
        validate_compilation_workload(
            project, project.conditions, refresh_hz=60,
            limits=CompilationLimits(max_events_per_run=1_000),
        )


def test_bundle_workload_bounds_masking_candidate_scans_before_compilation():
    project = masking_project(("number",))
    project.conditions[0].oddball_cycle_repeats_per_sequence = 10_000
    settings = condition_masking(project, project.conditions[0])
    assert settings is not None
    settings.base_overlays = []
    settings.base_visuals = [
        settings.base_visuals[0].model_copy(update={"visual_id": f"base-{index}"})
        for index in range(5_000)
    ]
    # Emitted scene events fit their budget, but 50,000 slots scanning 5,000
    # candidates each must fail without entering the masking compiler.
    with pytest.raises(CompileError, match="schedule work limit"):
        validate_compilation_workload(
            project, project.conditions, refresh_hz=60, limits=CompilationLimits(),
        )


def test_bundle_compilation_can_cancel_during_masking_slots(tmp_path, monkeypatch):
    import fpvs_studio.core.compiler_masking as masking_compiler

    project = masking_project(("number",))
    emitted = 0
    original = masking_compiler.SceneEvent

    def record_event(*args, **kwargs):
        nonlocal emitted
        emitted += 1
        return original(*args, **kwargs)

    def cancel():
        if emitted >= 10:
            raise InterruptedError("cancelled masking construction")

    monkeypatch.setattr(masking_compiler, "SceneEvent", record_event)
    with pytest.raises(InterruptedError, match="masking construction"):
        compile_session_plan(
            project, project_root=tmp_path, refresh_hz=60,
            limits=CompilationLimits(), cancel_check=cancel,
        )
    assert 10 <= emitted < 1_000


def test_catch_trials_keep_all_regular_soas_and_randomize_complete_blocks(tmp_path):
    project = catch_project()
    authored = project.model_dump()
    orders = set()
    catch_positions = set()
    catch_soas = set()
    for seed in range(24):
        plan = compile_session_plan(project, project_root=tmp_path, refresh_hz=60, random_seed=seed)
        assert plan.schema_version == "1.4.0"
        assert plan.total_runs == 30
        assert len(plan.blocks) == 3
        orders.add(tuple(block.entries[0].condition_id.split("-")[0] for block in plan.blocks))
        codes = Counter(entry.run_spec.condition.trigger_code for entry in plan.ordered_entries())
        assert codes == {
            **dict.fromkeys(range(1, 10), 3), **dict.fromkeys(range(10, 13), 1),
        }
        for block in plan.blocks:
            assert len(block.entries) == 10
            assert len({entry.condition_id.split("-")[0] for entry in block.entries}) == 1
            regular = [entry for entry in block.entries
                       if not entry.run_spec.scene_stream.is_catch_trial]
            catch, = [entry for entry in block.entries
                      if entry.run_spec.scene_stream.is_catch_trial]
            catch_positions.add(catch.index_within_block)
            catch_soas.add(catch.run_spec.scene_stream.soa_frames)
            for start in (0, 3, 6):
                assert {entry.run_spec.scene_stream.soa_frames
                        for entry in regular[start:start + 3]} == {1, 3, 6}
            for entry in block.entries:
                run = entry.run_spec
                scene = run.scene_stream
                assert run.trigger_events[0].frame_index == 0
                assert run.trigger_events[0].code == run.condition.trigger_code
                assert run.display.total_frames == 60
                identity = next(step for task in entry.post_tasks for step in task.steps
                                if step.step_id == "masking-identification")
                if scene.is_catch_trial:
                    assert scene.target_id is None
                    assert all(event.role != "target" for event in scene.events)
                    assert all(item.correct is None and item.score is None
                               for item in identity.items if item.selectable)
                else:
                    assert scene.target_id is not None
                    assert len([item for item in identity.items if item.correct]) == 1
            assert any(step.step_id == "masking-instructions"
                       for task in block.entries[0].pre_tasks for step in task.steps)
            assert any(step.step_id == "masking-thanks"
                       for task in block.entries[-1].post_tasks for step in task.steps)
        assert plan == compile_session_plan(
            project, project_root=tmp_path, refresh_hz=60, random_seed=seed,
        )
    assert len(orders) == 6
    assert catch_positions == set(range(10))
    assert catch_soas == {1, 3, 6}
    assert project.model_dump() == authored


def test_catch_omits_only_target_events_preserving_base_mask_and_fixation(tmp_path):
    project = catch_project()
    for condition in project.conditions:
        settings = condition_masking(project, condition)
        args = dict(refresh_hz=60, project_root=tmp_path, random_seed=109,
                    run_id="same-run", previous_base_id=None)
        regular = compile_masking_run(project, condition, settings, **args)
        catch = compile_masking_run(project, condition, settings, is_catch_trial=True, **args)
        assert catch.scene_stream.events == [
            event for event in regular.scene_stream.events if event.role != "target"
        ]
        assert catch.scene_stream.visuals == regular.scene_stream.visuals
        assert catch.display == regular.display
        assert catch.fixation == regular.fixation
        assert catch.scene_stream.background_rgb == regular.scene_stream.background_rgb
        assert catch.scene_stream.soa_frames == regular.scene_stream.soa_frames
        assert catch.scene_stream.requested_soa_ms == regular.scene_stream.requested_soa_ms


@pytest.mark.parametrize("problem,message", [
    ("missing", "same catch trial settings"),
    ("mismatch", "same catch trial settings"),
    ("ordinary_collision", "ordinary condition marker"),
    ("catch_collision", "distinct catch trigger code"),
])
def test_catch_configuration_errors_block_validation_and_compilation(tmp_path, problem, message):
    project = catch_project()
    if problem == "missing":
        project.condition_modifiers[0].masking.catch_trial = None
    elif problem == "mismatch":
        project.condition_modifiers[0].masking.catch_trial.trigger_code = 13
    else:
        for modifier in project.condition_modifiers:
            if modifier.masking.variant == "faces":
                modifier.masking.catch_trial.trigger_code = (
                    1 if problem == "ordinary_collision" else 10
                )
    report = validate_project(project, refresh_hz=60)
    assert any(message in issue.message and issue.severity.value == "error"
               for issue in report.issues)
    with pytest.raises(CompileError, match=message):
        compile_session_plan(project, project_root=tmp_path, refresh_hz=60, random_seed=5)


@pytest.mark.parametrize("code", [0, 256, True, 10.0])
def test_catch_marker_requires_strict_valid_event_code(code):
    with pytest.raises(ValueError):
        MaskingCatchTrialSettings(trigger_code=code)


def test_catch_schemas_roundtrip_and_reject_older_versions(tmp_path):
    project = catch_project()
    path = tmp_path / "project.json"
    save_project_file(project, path)
    assert load_project_file(path) == project
    payload = project.model_dump(mode="json")
    payload["schema_version"] = "1.7.0"
    with pytest.raises(ValueError, match="schema 1.8.0"):
        ProjectFile.model_validate(payload)

    config = export_project_config(project, tmp_path)
    assert config.format_version == 2
    assert config.toolbox.event_map == {
        **{condition.name: condition.trigger_code for condition in project.conditions},
        "Color catch": 10, "Faces catch": 11, "Number catch": 12,
    }
    imported = create_project_from_config(tmp_path / "imported", config)
    assert imported.project.condition_modifiers == project.condition_modifiers
    assert imported.project.schema_version == ProjectSchemaVersion.V1_17
    payload = legacy_config_payload(config, '1.5.0')
    with pytest.raises(ValueError, match="schema 1.6.0"):
        ProjectConfigFile.model_validate(payload)

    plan = compile_session_plan(project, project_root=tmp_path, refresh_hz=60, random_seed=5)
    assert SessionPlan.model_validate_json(plan.model_dump_json()) == plan
    payload = plan.model_dump(mode="json")
    payload["schema_version"] = "1.3.0"
    with pytest.raises(ValueError, match="schema 1.4.0"):
        SessionPlan.model_validate(payload)
    catch = next(entry.run_spec for entry in plan.ordered_entries()
                 if entry.run_spec.scene_stream.is_catch_trial)
    payload = catch.model_dump(mode="json")
    payload["schema_version"] = "1.4.0"
    with pytest.raises(ValueError, match="schema 1.5.0"):
        RunSpec.model_validate(payload)
    payload["schema_version"] = "1.5.0"
    payload["scene_stream"]["target_id"] = payload["scene_stream"]["visuals"][0]["visual_id"]
    with pytest.raises(ValueError, match="must not identify or present a target"):
        RunSpec.model_validate(payload)


def test_disabled_catch_retains_old_schema_and_serialization(tmp_path):
    project = masking_project(("color",))
    assert project.schema_version == ProjectSchemaVersion.V1_7
    assert "catch_trial" not in project.model_dump_json()
    plan = compile_session_plan(project, project_root=tmp_path, refresh_hz=60, random_seed=5)
    assert plan.schema_version == "1.3.0"
    assert "is_catch_trial" not in plan.model_dump_json()
    assert all(entry.run_spec.schema_version == "1.4.0" for entry in plan.ordered_entries())


def test_catch_condition_last_occurrence_tasks_follow_actual_scheduled_count(tmp_path):
    project = catch_project()
    project.task_modules.append(TaskModule(
        task_id="condition-last", name="After the final occurrence",
        steps=[TaskStep(step_id="done", kind="instruction", text="Finished", continue_key="space")],
    ))
    for condition in project.conditions:
        binding = TaskBinding(task_id="condition-last", occurrence=TaskOccurrence.LAST_OCCURRENCE)
        condition.pre_task_bindings.insert(0, binding)
        condition.post_task_bindings.insert(0, binding.model_copy(deep=True))
    catch_occurrences = set()
    for seed in range(24):
        plan = compile_session_plan(project, project_root=tmp_path, refresh_hz=60, random_seed=seed)
        for condition in project.conditions:
            entries = [entry for entry in plan.ordered_entries()
                       if entry.condition_id == condition.condition_id]
            expected = [False] * (len(entries) - 1) + [True]
            assert [any(task.task_id == "condition-last" for task in entry.pre_tasks)
                    for entry in entries] == expected
            assert [any(task.task_id == "condition-last" for task in entry.post_tasks)
                    for entry in entries] == expected
            catch_occurrences.update(index for index, entry in enumerate(entries)
                                     if entry.run_spec.scene_stream.is_catch_trial)
    assert catch_occurrences == {0, 1, 2, 3}


def test_automatic_catch_cannot_share_custom_oddball_without_optional_markers(tmp_path):
    from fpvs_studio.core.project_config import ProjectConfigError

    project = catch_project()
    project.settings.triggers.allow_nonstandard_oddball_trigger_code = True
    project.settings.triggers.oddball_trigger_code = 10
    report = validate_project(project, refresh_hz=60)
    assert any("Color catch" in item.message and "oddball" in item.message
               for item in report.issues)
    with pytest.raises(CompileError, match="Trigger code 10"):
        compile_session_plan(project, project_root=tmp_path, refresh_hz=60)
    with pytest.raises(ProjectConfigError, match="Trigger code 10"):
        export_project_config(project, tmp_path)

    project.settings.triggers.oddball_trigger_code = 13
    assert validate_project(project, refresh_hz=60).is_valid
    toolbox = export_project_config(project, tmp_path).toolbox
    assert toolbox.event_map["Color catch"] == 10
    assert toolbox.oddball_trigger_code == 13
