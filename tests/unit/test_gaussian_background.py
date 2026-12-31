"""Reproducible image fields, frozen schedules, original-plan parity and GPU budgeting."""

from __future__ import annotations

import random

import numpy as np
import pytest
from pydantic import ValidationError

from fpvs_studio.core.compiler import compile_run_spec, compile_session_plan
from fpvs_studio.core.compiler_support import CompileError
from fpvs_studio.core.enums import DutyCycleMode, StimulusModality
from fpvs_studio.core.gaussian_background import gray_schedule
from fpvs_studio.core.models import (
    ConditionPresentationSettings,
    GaussianGradient,
    GaussianGray,
    GaussianNoise,
)
from fpvs_studio.core.project_config import create_project_from_config, export_project_config
from fpvs_studio.core.run_spec import RunSpec
from fpvs_studio.core.serialization import load_project_file, save_project_file
from fpvs_studio.core.session_plan import SessionPlan
from fpvs_studio.core.special_conditions import ExplicitDetection
from fpvs_studio.core.validation import validate_project
from fpvs_studio.engines.graphics_readiness import estimate_run_spec_image_memory
from fpvs_studio.preprocessing.gaussian_background import background_image


def test_noise_field_has_fixed_grains_and_independent_samples() -> None:
    noise = GaussianNoise(mean=112, standard_deviation=19, grain_px=3, seed=23)
    pixels = np.asarray(background_image(noise, (653, 515)))
    assert pixels.shape == (515, 653, 3)
    assert np.array_equal(pixels[:, :, 0], pixels[:, :, 2])
    grid = pixels[::3, ::3, 0]
    assert np.array_equal(np.repeat(np.repeat(grid, 3, 0), 3, 1)[:515, :653], pixels[:, :, 0])
    assert grid.mean() == pytest.approx(112, abs=0.4)
    assert grid.std() == pytest.approx(19, abs=0.4)
    assert np.array_equal(pixels, background_image(noise, (653, 515)))
    changed_seed = noise.model_copy(update={"seed": 24})
    assert not np.array_equal(pixels, background_image(changed_seed, (653, 515)))


@pytest.mark.parametrize("grain", [1, 3])
def test_noise_matches_unblocked_random_sequence(grain) -> None:
    noise = GaussianNoise(mean=123, standard_deviation=90, grain_px=grain, seed=9)
    samples = np.random.Generator(np.random.PCG64(9)).normal(
        123, 90, size=((265 + grain - 1) // grain, (384 + grain - 1) // grain),
    )
    expected = np.clip(np.rint(samples), 0, 255).astype(np.uint8)
    actual = np.asarray(background_image(noise, (384, 265)))
    np.testing.assert_array_equal(actual[::grain, ::grain, 0], expected)


def test_gradient_matches_full_grid_with_partial_last_strip() -> None:
    value = GaussianGradient()
    sigma = 515 * value.sigma_percent / 100
    x, y = (np.arange(768) - 383.5) / sigma, (np.arange(515) - 257) / sigma
    expected = np.rint(np.exp(-0.5 * y[:, None]**2) * (255 * np.exp(-0.5 * x**2)))
    actual = np.asarray(background_image(value, (768, 515)))
    np.testing.assert_array_equal(actual[:, :, 0], expected)


def test_gradient_has_radial_falloff_relative_to_short_side() -> None:
    field = np.asarray(background_image(GaussianGradient(), (601, 301)))[:, :, 0]
    assert field[150, 300] == 255
    assert field[150, 360] == field[90, 300] == 155
    assert field[150, 0] == field[0, 0] == 0
    assert np.array_equal(field, field[::-1, ::-1])
    with pytest.raises(ValueError, match="display pixels"):
        background_image(GaussianGradient(), (16000, 16000))


def test_gray_schedule_is_repeatable_clipped_and_independent() -> None:
    state = random.getstate()
    value = GaussianGray(standard_deviation=128)
    assert gray_schedule(value, 5) == (163, 20, 142, 255, 237)
    assert {0, 255} <= set(gray_schedule(value, 100))
    assert random.getstate() == state


@pytest.mark.parametrize("payload", [
    {"kind": "noise", "grain_px": 0}, {"kind": "noise", "mean": 256},
    {"kind": "noise", "standard_deviation": -1}, {"kind": "noise", "seed": True},
    {"kind": "gradient", "sigma_percent": 101}, {"kind": "gradient", "seed": 1},
    {"kind": "varying_gray", "grain_px": 1}, {"kind": "unknown"},
    {"kind": "varying_gray", "algorithm": "unknown"},
])
def test_bad_parameters_cannot_silently_select_solid_color(payload) -> None:
    with pytest.raises(ValidationError):
        ConditionPresentationSettings.model_validate({"gaussian_background": payload})


@pytest.mark.parametrize("mode", list(DutyCycleMode))
@pytest.mark.parametrize("background", [GaussianNoise(), GaussianGradient(), GaussianGray()])
def test_background_roundtrip_and_schedule_parity(
    sample_project, sample_project_root, mode, background,
) -> None:
    condition = sample_project.conditions[0]
    condition.duty_cycle_mode = mode
    options = dict(refresh_hz=60, random_seed=33, project_root=sample_project_root)
    plain = compile_run_spec(sample_project, run_id="test", **options)
    assert "gaussian_background" not in sample_project.model_dump_json()
    assert "gaussian_background" not in plain.model_dump_json()
    assert "gray_levels" not in plain.model_dump_json()
    condition.presentation.gaussian_background = background
    path = sample_project_root / "project.json"
    save_project_file(sample_project, path)
    loaded = load_project_file(path)
    assert loaded.conditions[0].presentation.gaussian_background == background
    run = compile_run_spec(loaded, run_id="test", **options)
    assert run.display.gaussian_background == background
    assert run.display.gray_levels == gray_schedule(background, len(run.stimulus_sequence))
    assert RunSpec.model_validate_json(run.model_dump_json()) == run
    assert run.model_copy(update={"display": plain.display}) == plain
    assert run.display.total_frames == plain.display.total_frames
    estimate = estimate_run_spec_image_memory(run, viewport=(1300, 700))
    basic = estimate_run_spec_image_memory(plain)
    assert estimate.complete
    assert estimate.unique_image_variant_count == basic.unique_image_variant_count + 1
    assert estimate.texture_bytes > basic.texture_bytes
    larger = estimate_run_spec_image_memory(run, viewport=(2600, 1400))
    assert (larger.texture_bytes == estimate.texture_bytes) == isinstance(background, GaussianGray)


def test_frozen_schedule_roundtrip_and_bad_counts(sample_project, sample_project_root) -> None:
    sample_project.conditions[0].presentation.gaussian_background = GaussianGray(seed=13)
    plan = compile_session_plan(
        sample_project, refresh_hz=60, random_seed=57, project_root=sample_project_root,
    )
    assert SessionPlan.model_validate_json(plan.model_dump_json()) == plan
    run = plan.blocks[0].entries[0].run_spec
    for invalid in ([], run.display.gray_levels[:-1], [256] * len(run.stimulus_sequence)):
        payload = run.model_dump()
        payload["display"]["gray_levels"] = invalid
        with pytest.raises(ValidationError):
            RunSpec.model_validate(payload)


@pytest.mark.parametrize("value", [GaussianNoise(), GaussianGradient(), GaussianGray()])
def test_setup_config_preserves_background_and_marker_map(sample_project, tmp_path, value) -> None:
    original = export_project_config(sample_project, project_root=None)
    sample_project.conditions[0].presentation.gaussian_background = value
    config = export_project_config(sample_project, project_root=None)
    assert config.toolbox == original.toolbox
    scaffold = create_project_from_config(tmp_path, config)
    loaded = load_project_file(scaffold.project_root / "project.json")
    assert loaded.conditions[0].presentation.gaussian_background == value


def test_gaussian_background_rejected_for_word_conditions(sample_project) -> None:
    sample_project.stimulus_sets = [
        item.model_copy(update={
            "modality": StimulusModality.WORD, "source_dir": None,
            "resolution": None, "image_count": 0, "words": ["apple", "pear", "fig"],
        }) for item in sample_project.stimulus_sets
    ]
    sample_project.conditions[0].presentation.gaussian_background = GaussianGradient()
    report = validate_project(sample_project)
    assert any(issue.location.endswith("gaussian_background") for issue in report.issues)
    with pytest.raises(CompileError, match="Gaussian backgrounds require image"):
        compile_run_spec(sample_project, refresh_hz=60)


@pytest.mark.parametrize("mode", [DutyCycleMode.BLANK_50, DutyCycleMode.SINUSOIDAL])
def test_detection_gray_sequence_advances_only_on_image_cycles(sample_project, mode) -> None:
    condition = sample_project.conditions[0]
    condition.duty_cycle_mode = mode
    condition.special_condition = ExplicitDetection()
    original = compile_run_spec(sample_project, refresh_hz=60, random_seed=91)
    condition.presentation.gaussian_background = GaussianGray()
    run = compile_run_spec(sample_project, refresh_hz=60, random_seed=91)
    assert run.stimulus_sequence == original.stimulus_sequence
    assert run.trigger_events == original.trigger_events
    assert run.display.gray_levels == gray_schedule(GaussianGray(), 40 * 9)
    assert len(run.display.gray_levels) == len(run.stimulus_sequence)
    assert run.display.total_frames == 3600
