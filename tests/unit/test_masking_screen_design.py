"""Appearance edits on a Masking Color modifier must not change the experiment."""

from types import SimpleNamespace

from fpvs_studio.core.compiler import compile_session_plan
from fpvs_studio.core.condition_modifiers import (
    ModifierDefinition,
    apply_modifier_draft,
    assign_modifier,
)
from fpvs_studio.core.data_sharing import protocol_fingerprint
from fpvs_studio.core.masking_presets import (
    MASKING_COLORS,
    apply_masking_timing_defaults,
    create_masking_modifier,
)
from fpvs_studio.core.participant_design import ElementLayout, ParticipantStyle, ScreenDesign
from fpvs_studio.core.participant_screen import Style
from fpvs_studio.core.project_bundle import export_project_bundle, import_project_bundle
from fpvs_studio.core.project_config import export_project_config, write_project_config
from fpvs_studio.core.serialization import (
    load_project_file,
    model_to_json,
    save_project_file,
    write_json_file,
)
from fpvs_studio.gui.condition_task_drafts import (
    build_condition_task_models,
    condition_task_flow_from_document,
)
from fpvs_studio.preprocessing.manifest import create_empty_manifest, write_stimulus_manifest

_DEFAULTS = ParticipantStyle(
    background="#152637", style=Style(family="Open Sans", bold=False, padding=0),
)


def _masking_color(sample_project):
    return apply_masking_timing_defaults(assign_modifier(
        sample_project, create_masking_modifier(variant="color"),
        [sample_project.conditions[0].condition_id],
    ))


def _edit_and_reopen(project, root, edits):
    """Exercise both task-editor conversions and the modifier dialog's staged Apply."""
    project = project.model_copy(update={"participant_style": _DEFAULTS})
    condition = project.conditions[0]
    document = SimpleNamespace(project=project, get_condition=lambda key: condition)
    draft = condition_task_flow_from_document(document, condition.condition_id)
    for module in [*draft.pre_modules, *draft.post_modules]:
        for step in module.steps:
            if step.step_id in edits:
                step.screen_designs["step"] = edits[step.step_id]

    modules, pre, post, copies = build_condition_task_models(draft, project_root=root)
    assert not copies
    assert pre == condition.pre_task_bindings
    assert post == condition.post_task_bindings
    modifier = project.condition_modifiers[0]
    definition = ModifierDefinition(modifier=modifier, task_modules=modules)
    key = modifier.modifier_id
    edited = apply_modifier_draft(
        project, {key: definition}, {key: [condition.condition_id]},
    )
    path = root / "project.json"
    save_project_file(edited, path)
    return load_project_file(path)


def test_masking_color_keeps_pre_and_post_designs_without_changing_playback(
    sample_project, sample_project_root,
):
    project = _masking_color(sample_project)

    def compiled(source):
        return compile_session_plan(
            source, project_root=sample_project_root, refresh_hz=60,
            random_seed=124, session_id="masking-color",
        )

    original = model_to_json(project)
    baseline = model_to_json(compiled(project))
    designs = {
        "masking-instructions": ScreenDesign(background="#102030"),
        "masking-pas": ScreenDesign(style=Style(color="#ffffff", size=24)),
        "masking-identification": ScreenDesign(style=Style(accent="#abcdef")),
        "masking-frequency": ScreenDesign(style=Style(size=22)),
        "masking-thanks": ScreenDesign(background="#212134"),
    }
    first = _edit_and_reopen(project, sample_project_root, designs)
    assert model_to_json(project) == original
    revision = ScreenDesign(
        elements={"prompt": ElementLayout(style=Style(bold=True, color="#fcfcfc"))},
    )
    second = _edit_and_reopen(first, sample_project_root, {"masking-identification": revision})
    for restored, expected in (
        (first, designs), (second, {**designs, "masking-identification": revision}),
    ):
        steps = {s.step_id: s for module in restored.task_modules for s in module.steps}
        assert {key: s.screen_designs for key, s in steps.items() if s.screen_designs} == {
            key: {"step": design} for key, design in expected.items()
        }
        identity = steps["masking-identification"]
        assert identity.randomize_positions and not identity.randomize_options
        assert {item.item_id: item.color_rgb for item in identity.items} == MASKING_COLORS
        # The seeded plan includes precise geometry, target answers and realized positions.
        assert restored.participant_style == _DEFAULTS
        assert model_to_json(compiled(restored)) == baseline
        restored.participant_style = None
        for step in steps.values():
            step.screen_designs.clear()
        assert model_to_json(restored) == original


def test_masking_designs_transfer_in_bundles_and_leave_toolbox_exports_unchanged(
    sample_project, sample_project_root, tmp_path,
):
    root = sample_project_root
    project = _masking_color(sample_project)
    write_stimulus_manifest(root, create_empty_manifest(project.meta.project_id))
    design = ScreenDesign(background="#214365")
    styled = _edit_and_reopen(
        project, root, {"masking-instructions": design, "masking-identification": design},
    )
    original = model_to_json(styled)
    plan = compile_session_plan(project, project_root=root, refresh_hz=60, random_seed=34)
    completed = root / "runs" / plan.session_id
    write_json_file(completed / "session_plan.json", plan)
    for session in (None, completed):
        baseline = export_project_config(project, root, completed_session_dir=session)
        actual = export_project_config(styled, root, completed_session_dir=session)
        # Only the export timestamp varies.
        actual.producer.exported_at = baseline.producer.exported_at
        expected_path = tmp_path / "baseline.fpvsconfig"
        actual_path = tmp_path / "designed.fpvsconfig"
        write_project_config(expected_path, baseline)
        write_project_config(actual_path, actual)
        assert actual_path.read_bytes() == expected_path.read_bytes()
    assert model_to_json(styled) == original
    bundle = tmp_path / "editable.fpvsbundle"
    export_project_bundle(root, bundle)
    imported = import_project_bundle(bundle, tmp_path / "receiver")
    reopened = load_project_file(imported.project_root / "project.json")
    assert reopened.participant_style == styled.participant_style == _DEFAULTS
    assert reopened.task_modules == styled.task_modules
    assert sum(bool(s.screen_designs) for m in reopened.task_modules for s in m.steps) == 2


def test_sharing_protocol_ignores_designs_but_detects_changed_instructions(
    sample_project, sample_project_root,
):
    project = _masking_color(sample_project)
    baseline = protocol_fingerprint(project, sample_project_root)
    styled = _edit_and_reopen(project, sample_project_root, {
        "masking-instructions": ScreenDesign(background="#215687"),
        "masking-identification": ScreenDesign(style=Style(bold=True)),
    })
    assert styled.participant_style == _DEFAULTS
    assert protocol_fingerprint(styled, sample_project_root) == baseline
    steps = {s.step_id: s for module in styled.task_modules for s in module.steps}
    steps["masking-instructions"].items[0].text = "Follow the new instructions."
    assert protocol_fingerprint(styled, sample_project_root) != baseline
