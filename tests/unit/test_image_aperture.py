"""Spatial contrast, alpha preservation, compiled timing and project round trips."""

from __future__ import annotations

from math import exp

import numpy as np
import pytest
from PIL import Image
from pydantic import ValidationError

from fpvs_studio.core.compiler import compile_run_spec, compile_session_plan
from fpvs_studio.core.compiler_support import CompileError
from fpvs_studio.core.condition_modifiers import assign_modifier
from fpvs_studio.core.enums import DutyCycleMode, StimulusModality
from fpvs_studio.core.masking_presets import create_masking_modifier
from fpvs_studio.core.models import (
    ConditionPresentationSettings,
    GaussianAperture,
    GaussianNoise,
    SoftEdgeAperture,
)
from fpvs_studio.core.modifier_presets import apply_modifier_project
from fpvs_studio.core.project_config import create_project_from_config, export_project_config
from fpvs_studio.core.run_spec import RunSpec
from fpvs_studio.core.serialization import load_project_file, save_project_file
from fpvs_studio.core.session_plan import SessionPlan
from fpvs_studio.core.special_conditions import ExplicitDetection
from fpvs_studio.core.validation import validate_project
from fpvs_studio.engines.graphics_readiness import (
    estimate_run_spec_image_memory,
    image_render_key_for_event,
)
from fpvs_studio.engines.psychopy_stimuli import stimulus_render_key
from fpvs_studio.preprocessing.image_aperture import aperture_mask, apply_aperture
from fpvs_studio.support.error_explanations import describe_error


@pytest.mark.parametrize("size", [(101, 201), (451, 452), (518, 312), (1, 1)])
@pytest.mark.parametrize("value", [GaussianAperture(), SoftEdgeAperture()])
def test_aperture_circular_about_pixel_centers(value, size) -> None:
    w, h = size
    mask = np.asarray(aperture_mask(value, size))
    assert mask.shape == (h, w)
    assert np.array_equal(mask, mask[::-1, ::-1])
    assert np.array_equal(mask, np.asarray(aperture_mask(value, (h, w))).T)
    yy, xx = np.ogrid[:h, :w]
    radius = np.sqrt((xx - (w - 1) / 2) ** 2 + (yy - (h - 1) / 2) ** 2)
    radius *= 100 / min(size)
    distance = np.maximum(radius - getattr(value, "inner_radius_percent", 0), 0)
    expected = np.rint(255 * np.exp(-(distance ** 2) / (2 * value.sigma_percent ** 2)))
    np.testing.assert_array_equal(mask, expected)


def test_width_and_unattenuated_center_are_independent() -> None:
    wide = SoftEdgeAperture(inner_radius_percent=20, sigma_percent=10)
    tight = SoftEdgeAperture(inner_radius_percent=20, sigma_percent=5)
    a, b = [np.asarray(aperture_mask(value, (200, 300))) for value in (wide, tight)]
    assert np.all(a[150, 60:140] == 255)
    assert np.all(b[150, 60:140] == 255)
    assert a[150, 159] > b[150, 159]
    assert abs(a[150, 159] - 255 * exp(-0.5)) < 5
    assert a[150, 0] > b[150, 0] == 0


@pytest.mark.parametrize("mode", ["RGB", "RGBA", "L", "LA"])
def test_mask_preserves_original_and_multiplies_existing_opacity(mode) -> None:
    pixels = Image.new("RGBA", (301, 181), (15, 86, 153, 117)).convert(mode)
    original = np.array(pixels.convert("RGBA"))
    mask = aperture_mask(GaussianAperture(), pixels.size)
    result = np.asarray(apply_aperture(pixels, mask))
    np.testing.assert_array_equal(pixels.convert("RGBA"), original)
    np.testing.assert_array_equal(result[:, :, :3], original[:, :, :3])
    alpha = np.rint(original[:, :, 3].astype(float) * np.asarray(mask) / 255)
    np.testing.assert_array_equal(result[:, :, 3], alpha)
    with pytest.raises(ValueError, match="dimensions"):
        apply_aperture(pixels, mask.resize((301, 182)))


@pytest.mark.parametrize("payload", [
    {"kind": "unknown"}, {"kind": "gaussian", "sigma_percent": True},
    {"kind": "gaussian", "sigma_percent": 0},
    {"kind": "gaussian", "inner_radius_percent": 50},
    {"kind": "gaussian", "algorithm": "unknown"},
    {"kind": "soft_edge", "sigma_percent": 51},
    {"kind": "soft_edge", "inner_radius_percent": 0},
    {"kind": "soft_edge", "inner_radius_percent": 50},
])
def test_invalid_aperture_rejected(payload) -> None:
    with pytest.raises(ValidationError):
        ConditionPresentationSettings.model_validate({"aperture": payload})


@pytest.mark.parametrize("mode", list(DutyCycleMode))
@pytest.mark.parametrize("value", [
    GaussianAperture(sigma_percent=25), SoftEdgeAperture(inner_radius_percent=17, sigma_percent=6),
])
def test_aperture_roundtrip_and_schedule_parity(
    sample_project, sample_project_root, mode, value,
) -> None:
    condition = sample_project.conditions[0]
    condition.duty_cycle_mode = mode
    options = dict(refresh_hz=60, random_seed=33, project_root=sample_project_root)
    plain = compile_run_spec(sample_project, run_id="test", **options)
    assert "aperture" not in sample_project.model_dump_json()
    assert "aperture" not in plain.model_dump_json()
    condition.presentation.aperture = value
    path = sample_project_root / "project.json"
    save_project_file(sample_project, path)
    loaded = load_project_file(path)
    assert loaded.conditions[0].presentation.aperture == value
    run = compile_run_spec(loaded, run_id="test", **options)
    assert run.display.aperture == value
    assert RunSpec.model_validate_json(run.model_dump_json()) == run
    assert run.model_copy(update={"display": plain.display}) == plain
    assert run.display.model_copy(update={"aperture": None}) == plain.display
    event = run.stimulus_sequence[0]
    key = stimulus_render_key(event, run_spec=run)
    assert key == image_render_key_for_event(event, run_spec=run)
    assert key != stimulus_render_key(event, run_spec=plain)
    modes = {ev.image_path: "RGB" for ev in run.stimulus_sequence}
    estimate = estimate_run_spec_image_memory(run, decoded_modes=modes)
    basic = estimate_run_spec_image_memory(plain, decoded_modes=modes)
    assert estimate.complete and estimate.texture_bytes == basic.texture_bytes
    assert estimate.estimated_peak_cpu_bytes > basic.estimated_peak_cpu_bytes
    assert estimate.unique_image_variant_count == basic.unique_image_variant_count
    assert estimate == estimate_run_spec_image_memory(run)


def test_frozen_plan_and_saved_background_mutually_exclusive(sample_project, sample_project_root):
    with pytest.raises(ValidationError, match="saved Gaussian"):
        ConditionPresentationSettings(
            aperture=GaussianAperture(), gaussian_background=GaussianNoise(),
        )
    sample_project.conditions[0].presentation.aperture = SoftEdgeAperture()
    plan = compile_session_plan(
        sample_project, refresh_hz=60, random_seed=57, project_root=sample_project_root,
    )
    assert SessionPlan.model_validate_json(plan.model_dump_json()) == plan
    run = plan.blocks[0].entries[0].run_spec
    assert run.display.aperture == SoftEdgeAperture()
    for invalid in ({"gaussian_background": GaussianNoise()}, {"image_sampling": None}):
        payload = run.model_dump()
        payload["display"].update(invalid)
        with pytest.raises(ValidationError):
            RunSpec.model_validate(payload)


@pytest.mark.parametrize("value", [GaussianAperture(), SoftEdgeAperture()])
def test_config_preserves_aperture_and_marker_map(sample_project, tmp_path, value) -> None:
    original = export_project_config(sample_project, project_root=None)
    sample_project.conditions[0].presentation.aperture = value
    config = export_project_config(sample_project, project_root=None)
    assert config.toolbox == original.toolbox
    scaffold = create_project_from_config(tmp_path, config)
    loaded = load_project_file(scaffold.project_root / "project.json")
    assert loaded.conditions[0].presentation.aperture == value


@pytest.mark.parametrize("key,value", [
    ("aperture", GaussianAperture()), ("aperture", SoftEdgeAperture()),
    ("gaussian_background", GaussianNoise()),
])
def test_masking_conflict_keeps_the_effect_editable(sample_project, tmp_path, key, value):
    condition = sample_project.conditions[0]
    modifier = create_masking_modifier(variant="color", modifier_id="mask", soa_ms=200)
    setattr(condition.presentation, key, value)
    draft = assign_modifier(sample_project, modifier, [condition.condition_id])
    with pytest.raises(ValueError, match="Image aperture.*choose None") as conflict:
        apply_modifier_project(tmp_path, draft)
    assert "Image aperture to None" in describe_error("Condition modifiers", conflict.value)
    assert getattr(condition.presentation, key) == value
    assert not sample_project.condition_modifiers
    assert not list(tmp_path.iterdir())
    if key == "aperture":
        with pytest.raises(CompileError, match="apertures are unavailable"):
            compile_run_spec(draft, refresh_hz=60)
    setattr(draft.conditions[0].presentation, key, None)
    assert apply_modifier_project(tmp_path, draft).condition_modifiers


def test_image_only(sample_project) -> None:
    sample_project.stimulus_sets = [
        item.model_copy(update={
            "modality": StimulusModality.WORD, "source_dir": None,
            "resolution": None, "image_count": 0, "words": ["apple", "pear", "fig"],
        }) for item in sample_project.stimulus_sets
    ]
    sample_project.conditions[0].presentation.aperture = GaussianAperture()
    report = validate_project(sample_project)
    assert any(issue.location.endswith("aperture") for issue in report.issues)
    with pytest.raises(CompileError, match="Apertures require image"):
        compile_run_spec(sample_project, refresh_hz=60)


@pytest.mark.parametrize("mode", [DutyCycleMode.BLANK_50, DutyCycleMode.SINUSOIDAL])
def test_detection_schedule_unchanged(sample_project, mode) -> None:
    condition = sample_project.conditions[0]
    condition.duty_cycle_mode = mode
    condition.special_condition = ExplicitDetection()
    original = compile_run_spec(sample_project, refresh_hz=60, random_seed=91)
    condition.presentation.aperture = SoftEdgeAperture()
    run = compile_run_spec(sample_project, refresh_hz=60, random_seed=91)
    assert run.stimulus_sequence == original.stimulus_sequence
    assert run.trigger_events == original.trigger_events
    assert run.detection == original.detection
    assert run.display.total_frames == 3600
