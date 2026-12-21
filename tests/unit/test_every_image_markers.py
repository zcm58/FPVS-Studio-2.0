"""Marker mapping and timing contracts for ordinary FPVS image streams."""

import pytest

from fpvs_studio.core.compiler import CompileError, compile_run_spec
from fpvs_studio.core.enums import DutyCycleMode, StimulusModality
from fpvs_studio.core.models import ProjectFile
from fpvs_studio.core.run_spec import RunSpec
from fpvs_studio.core.trigger_codes import (
    assigned_event_marker_codes,
    event_marker_assignment_error,
    require_available_codes,
    supports_every_image_markers,
)
from fpvs_studio.core.validation import validate_project


@pytest.mark.parametrize("presentation", list(DutyCycleMode))
@pytest.mark.parametrize("oddball_code", [55, 88])
def test_every_image_uses_one_pulse_per_onset_without_retiming(
    sample_project, sample_project_root, presentation, oddball_code,
):
    condition = sample_project.conditions[0]
    condition.oddball_cycle_repeats_per_sequence = 2
    condition.duty_cycle_mode = presentation
    sample_project.settings.fixation_task.enabled = False
    sample_project.settings.triggers.oddball_trigger_code = oddball_code
    sample_project.settings.triggers.allow_nonstandard_oddball_trigger_code = oddball_code != 55
    compile_options = dict(refresh_hz=60.0, project_root=sample_project_root, random_seed=41)
    standard = compile_run_spec(sample_project, **compile_options)
    assert "marker_mode" not in sample_project.model_dump()["settings"]["triggers"]
    assert "base_trigger_code" not in sample_project.model_dump()["conditions"][0]
    assert "marker_mode" not in standard.model_dump()

    sample_project.settings.triggers.marker_mode = "every_image"
    condition.base_trigger_code = 31
    saved_project = ProjectFile.model_validate_json(sample_project.model_dump_json())
    every = compile_run_spec(saved_project, **compile_options)
    restored_run = RunSpec.model_validate_json(every.model_dump_json())

    assert restored_run.marker_mode == "every_image"
    assert every.stimulus_sequence == standard.stimulus_sequence
    assert every.display == standard.display
    assert every.fixation_events == standard.fixation_events
    assert [pulse.frame_index for pulse in every.trigger_events] == [
        item.on_start_frame for item in standard.stimulus_sequence
    ]
    anchors = [pulse for pulse in every.trigger_events if pulse.label != "base_onset"]
    assert anchors == standard.trigger_events
    assert [pulse.code for pulse in every.trigger_events[:5]] == [1, 31, 31, 31, oddball_code]
    assert saved_project.conditions[0].base_trigger_code == 31

    invalid = restored_run.model_dump()
    invalid["trigger_events"].pop()
    with pytest.raises(ValueError, match="one marker at each image onset"):
        RunSpec.model_validate(invalid)


@pytest.mark.parametrize("mode", ["standard", "every_image"])
@pytest.mark.parametrize("oddball_code", [55, 100])
def test_optional_fixation_marker_adds_only_a_pre_stream_event(
    sample_project, sample_project_root, mode, oddball_code,
):
    condition = sample_project.conditions[0]
    condition.base_trigger_code = 31 if mode == "every_image" else None
    condition.oddball_cycle_repeats_per_sequence = 2
    condition.presentation.pre_stream_fixation_seconds = 2
    sample_project.settings.fixation_task.enabled = False
    triggers = sample_project.settings.triggers
    triggers.marker_mode = mode
    triggers.oddball_trigger_code = oddball_code
    triggers.allow_nonstandard_oddball_trigger_code = oddball_code != 55
    options = dict(
        refresh_hz=60.0, project_root=sample_project_root, random_seed=41, run_id="lead-in",
    )

    without = compile_run_spec(sample_project, **options)
    assert "fixation_lead_in_code" not in triggers.model_dump()
    triggers.fixation_lead_in_code = 101
    reopened = ProjectFile.model_validate_json(sample_project.model_dump_json())
    assert reopened.settings.triggers.fixation_lead_in_code == 101

    run = RunSpec.model_validate_json(compile_run_spec(reopened, **options).model_dump_json())
    lead, start, *_ = run.trigger_events
    assert (lead.frame_index, lead.code, lead.label) == (-120, 101, "fixation_lead_in")
    assert (start.frame_index, start.code, start.label) == (0, 1, "condition_start")
    assert [event.code for event in run.trigger_events if event.label == "oddball_onset"] == [
        oddball_code, oddball_code,
    ]
    assert run.model_copy(update={"trigger_events": run.trigger_events[1:]}).model_dump_json() == (
        without.model_dump_json()
    )

    malformed = run.model_dump()
    malformed["trigger_events"][0]["frame_index"] += 1
    with pytest.raises(ValueError, match="must start a visible FPVS lead-in"):
        RunSpec.model_validate(malformed)
    malformed["trigger_events"][0]["frame_index"] = -120
    malformed["trigger_events"][1]["frame_index"] = 1
    with pytest.raises(ValueError, match="condition start must mark the first stimulus"):
        RunSpec.model_validate(malformed)


@pytest.mark.parametrize("duration,show_cross", [(0, True), (2, False)])
def test_no_fixation_marker_if_lead_in_is_blank_or_zero(
    sample_project, sample_project_root, duration, show_cross,
):
    sample_project.settings.triggers.fixation_lead_in_code = 101
    sample_project.settings.fixation_task.enabled = False
    sample_project.settings.fixation_task.show_cross = show_cross
    sample_project.conditions[0].presentation.pre_stream_fixation_seconds = duration
    run = compile_run_spec(sample_project, refresh_hz=60.0, project_root=sample_project_root)

    assert run.pre_stream_fixation_frames == duration * 60
    assert run.fixation_lead_in_marker is None
    assert run.trigger_events[0].frame_index == 0


@pytest.mark.parametrize("code", [1, 31, 55, 58, 59, 100])
def test_fixation_code_must_be_distinct_and_available(sample_project, code):
    triggers = sample_project.settings.triggers
    triggers.marker_mode = "every_image"
    triggers.oddball_trigger_code = 100
    triggers.allow_nonstandard_oddball_trigger_code = True
    sample_project.conditions[0].base_trigger_code = 31
    assert code in assigned_event_marker_codes(sample_project)

    triggers.fixation_lead_in_code = code
    with pytest.raises(ValueError, match=fr"(Trigger code |reserves ){code}\b"):
        require_available_codes(sample_project)


@pytest.mark.parametrize("reserved", [55, 58, 59])
def test_reserved_codes_cannot_become_base_codes(sample_project, reserved):
    sample_project.settings.triggers.marker_mode = "every_image"
    sample_project.conditions[0].base_trigger_code = reserved
    with pytest.raises(ValueError, match=f"reserves {reserved}"):
        require_available_codes(sample_project)


def test_map_checks_collisions_and_preserves_incomplete_authoring_drafts(sample_project):
    first = sample_project.conditions[0]
    first.base_trigger_code = 31
    sample_project.settings.triggers.marker_mode = "every_image"
    second = first.model_copy(update={"condition_id": "next", "name": "Next",
                                      "trigger_code": 2, "base_trigger_code": None})
    staged = sample_project.model_copy(update={"conditions": [first, second]})

    require_available_codes(staged, sample_project)
    assert "Choose a base image code" in event_marker_assignment_error(staged)
    assert any("Choose a base image code" in issue.message
               for issue in validate_project(staged).issues)

    second.base_trigger_code = 31
    with pytest.raises(ValueError, match="Trigger code 31 is shared"):
        require_available_codes(staged, sample_project)
    second.base_trigger_code = 1
    with pytest.raises(ValueError, match="Trigger code 1 is shared"):
        require_available_codes(staged, sample_project)
    second.base_trigger_code = 32
    second.trigger_code = 31
    with pytest.raises(ValueError, match="Trigger code 31 is shared"):
        require_available_codes(staged, sample_project)
    second.trigger_code = 2
    staged.settings.triggers.allow_nonstandard_oddball_trigger_code = True
    staged.settings.triggers.oddball_trigger_code = 32
    with pytest.raises(ValueError, match="Trigger code 32 is shared"):
        require_available_codes(staged)
    staged.settings.triggers.oddball_trigger_code = 88
    assert event_marker_assignment_error(staged) == ""
    assert assigned_event_marker_codes(staged) >= {0, 1, 2, 31, 32, 55, 58, 59, 88}


def test_every_image_rejects_oddball_on_condition_start(sample_project, sample_project_root):
    sample_project.settings.protocol.oddball_every_n = 1
    sample_project.settings.triggers.marker_mode = "every_image"
    sample_project.conditions[0].base_trigger_code = 31
    with pytest.raises(CompileError, match="oddball interval of at least 2"):
        compile_run_spec(sample_project, refresh_hz=60.0, project_root=sample_project_root)


def test_every_image_excludes_word_conditions(sample_project):
    condition = sample_project.conditions[0]
    assert supports_every_image_markers(sample_project, condition)
    for stimulus_set in sample_project.stimulus_sets:
        stimulus_set.modality = StimulusModality.WORD
    assert not supports_every_image_markers(sample_project, condition)
    sample_project.settings.triggers.marker_mode = "every_image"
    error = event_marker_assignment_error(sample_project)
    assert "requires at least one standard FPVS image condition" in error
