"""Compilation helpers for project-owned condition task modules."""

from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from fpvs_studio.core.attentional_blink_presets import RECALL_QUESTION_PHASES, RECALL_TASK_ID
from fpvs_studio.core.backward_counting import backward_counting_steps
from fpvs_studio.core.compiler_support import CompileError, check_compilation_cancelled
from fpvs_studio.core.condition_modifiers import (
    ConditionModifier,
    modifier_condition_ids,
    modifier_task_ids,
    validate_condition_modifiers,
    validate_image_memory_modules,
)
from fpvs_studio.core.models import Condition, ProjectFile
from fpvs_studio.core.paths import resolve_project_relative_path
from fpvs_studio.core.post_questions import compile_post_question_context
from fpvs_studio.core.run_spec import AttentionalBlinkStreamRunSpec, RunSpec
from fpvs_studio.core.session_plan import SessionEntry
from fpvs_studio.core.task_models import (
    BackwardCountingConfig,
    BackwardCountingRole,
    BackwardCountingSpec,
    ConditionModifierKind,
    ImageMemoryRole,
    ImageMemorySpec,
    ModifierProvenance,
    PostQuestionnaireContext,
    TaskBinding,
    TaskLayoutMode,
    TaskModule,
    TaskModuleSpec,
    TaskOccurrence,
    TaskPhase,
    TaskQuestionKind,
    TaskStep,
    TaskStepKind,
    TaskStepSpec,
)

SUPPORTED_TASK_IMAGE_SUFFIXES = frozenset({".jpg", ".jpeg", ".png"})


def relocate_masking_lead_ins(entries: list[SessionEntry]) -> None:
    """Keep authored cross-to-stream timing clear of inter-run preparation and exports.

    Only a masking group's inter-run trailing fixation moves; the source order on
    screen stays break, fixation, stream. Its authored identity and modifier provenance
    stay intact, but its response record belongs to the next entry's pre-condition phase.
    The final cross and thanks remain post-condition, and editable modules are unchanged.
    """
    for current, following in zip(entries, entries[1:], strict=False):
        for module_index, module in enumerate(current.post_tasks):
            if module.modifier is None or module.modifier.kind != ConditionModifierKind.MASKING:
                continue
            for step_index, step in enumerate(module.steps):
                if step.step_id != "masking-break-fixation":
                    continue
                if (
                    any(task.post_question_context is None
                        for task in current.post_tasks[module_index + 1:])
                    or step_index != len(module.steps) - 1
                    or module.repeat_count != 1
                    or any(item.branch_rules or item.repeat_count != 1 for item in module.steps)
                    or step.kind not in {TaskStepKind.INSTRUCTION, TaskStepKind.TIMED_FEEDBACK}
                    or step.duration_seconds is None
                    or step.continue_key is not None
                    or step.allowed_keys
                    or step.require_response
                    or step.questions
                    or any(item.selectable for item in step.items)
                    or step.max_attempts != 1
                ):
                    raise CompileError(
                        "Masking break fixation must be the final, timed non-response screen "
                        "of a single-pass, branch-free final post-task."
                    )
                lead_in = module.model_copy(
                    deep=True, update={"phase": TaskPhase.PRE_CONDITION, "steps": [step]},
                )
                following.pre_tasks.insert(0, lead_in)
                if len(module.steps) == 1:
                    current.post_tasks.pop(module_index)
                else:
                    module.steps = module.steps[:-1]
                break


@dataclass(frozen=True)
class _ImageMemoryPair:
    study: TaskStep
    recognition: TaskStep
    spec: ImageMemorySpec


class TaskCompilationInputs:
    """Indexes and media checks owned only by the current compilation invocation."""

    def __init__(self, project: ProjectFile, project_root: Path | None) -> None:
        self.project_root = project_root
        self.modules = {module.task_id: module for module in project.task_modules}
        self.owners = {
            task_id: modifier for modifier in project.condition_modifiers
            for task_id in modifier_task_ids(modifier)
        }
        self._assets: dict[tuple[str, str], Path] = {}
        self._hashes: dict[Path, str] = {}
        self.memory_pairs: dict[tuple[str, str, str, int, int, int, int], _ImageMemoryPair] = {}

    def asset(self, task_id: str, image_path: str) -> Path:
        key = (task_id, image_path)
        if key not in self._assets:
            self._assets[key] = _validate_task_asset(
                task_id=task_id, image_path=image_path, project_root=self.project_root,
            )
        return self._assets[key]

    def asset_hash(self, task_id: str, image_path: str) -> str:
        path = self.asset(task_id, image_path)
        if path not in self._hashes:
            digest = hashlib.sha256()
            with path.open("rb") as handle:
                for chunk in iter(lambda: handle.read(65_536), b""):
                    check_compilation_cancelled()
                    digest.update(chunk)
            self._hashes[path] = digest.hexdigest()
        return self._hashes[path]


def compile_condition_tasks(
    project: ProjectFile,
    condition: Condition,
    *,
    phase: TaskPhase,
    block_index: int,
    block_count: int,
    session_seed: int,
    run_id: str,
    project_root: Path | None,
    run_spec: RunSpec | None = None,
    global_order_index: int = 0,
    inputs: TaskCompilationInputs | None = None,
    stream_group_index: int | None = None,
    stream_group_count: int | None = None,
) -> list[TaskModuleSpec]:
    """Compile the applicable task bindings for one concrete session entry."""

    if inputs is None:
        inputs = TaskCompilationInputs(project, project_root)
    modules = inputs.modules
    bindings = (
        condition.pre_task_bindings
        if phase == TaskPhase.PRE_CONDITION
        else condition.post_task_bindings
    )
    compiled: list[TaskModuleSpec] = []
    for binding_index, binding in enumerate(bindings):
        check_compilation_cancelled()
        bound_module = modules.get(binding.task_id)
        if bound_module is not None and bound_module.simple_post_questions and (
            phase != TaskPhase.POST_CONDITION or binding.occurrence != TaskOccurrence.EVERY_ENTRY
        ):
            raise CompileError(
                "Post-condition Questions must run after every condition presentation."
            )
        if not _binding_applies(
            binding,
            block_index=block_index,
            block_count=block_count,
            global_order_index=global_order_index,
            stream_group_index=stream_group_index,
            stream_group_count=stream_group_count,
        ):
            continue
        module = modules.get(binding.task_id)
        if module is None:
            raise CompileError(
                f"Condition '{condition.name}' references missing task module "
                f"'{binding.task_id}'."
            )
        task_seed = _task_seed(
            session_seed=session_seed,
            run_id=run_id,
            phase=phase,
            binding_index=binding_index,
            task_id=module.task_id,
        )
        counting_spec = _compile_backward_counting(
            module, inputs=inputs, condition=condition, phase=phase,
            block_index=block_index, block_count=block_count,
            global_order_index=global_order_index, session_seed=session_seed,
            run_id=run_id, run_spec=run_spec,
        )
        memory_spec, memory_steps = _compile_image_memory(
            module, inputs=inputs, condition=condition, phase=phase,
            block_index=block_index, block_count=block_count,
            global_order_index=global_order_index, session_seed=session_seed,
            run_id=run_id,
        )
        owner = inputs.owners.get(module.task_id)
        post_question_context = None
        if module.simple_post_questions:
            if owner is not None:
                raise CompileError(
                "Post-condition Questions must use a separate after-only module."
            )
            try:
                post_question_context = compile_post_question_context(
                    module, condition_id=condition.condition_id, condition_name=condition.name,
                    presentation_index=block_index + 1, presentation_count=block_count,
                )
            except ValueError as exc:
                raise CompileError(str(exc)) from exc
        compiled.append(
            _compile_task_module(
                module,
                phase=phase,
                occurrence=binding.occurrence,
                random_seed=task_seed,
                inputs=inputs,
                counting_spec=counting_spec,
                memory_spec=memory_spec,
                source_steps=memory_steps,
                modifier=_modifier_provenance(owner) if owner else None,
                post_question_context=post_question_context,
            )
        )
    if phase == TaskPhase.POST_CONDITION:
        from fpvs_studio.core.masking import condition_masking

        masking = condition_masking(project, condition)
        if masking is not None:
            if run_spec is None or run_spec.scene_stream is None:
                raise CompileError("Masking identification requires the compiled run target.")
            target_id = run_spec.scene_stream.target_id
            is_catch = bool(run_spec.scene_stream.is_catch_trial)
            if not is_catch and (target_id is None or target_id not in masking.target_answers):
                raise CompileError("The masking run target is missing its identification answer.")
            answer_id = masking.target_answers[target_id] if target_id is not None else None
            for compiled_module in compiled:
                for step in compiled_module.steps:
                    if step.step_id != "masking-identification":
                        continue
                    if not is_catch and answer_id not in {
                        item.item_id for item in step.items if item.selectable
                    }:
                        raise CompileError(
                            "The presented masking target has no identification option."
                        )
                    for item in step.items:
                        if item.selectable:
                            item.correct = None if is_catch else item.item_id == answer_id
                            item.score = None if is_catch else float(bool(item.correct))
        for compiled_module in compiled:
            if compiled_module.task_id == RECALL_TASK_ID:
                if run_spec is None:
                    raise CompileError("Target number recall requires the compiled burst targets.")
                _resolve_attentional_blink_recall(compiled_module, run_spec)
    return compiled


def _resolve_attentional_blink_recall(module: TaskModuleSpec, run_spec: RunSpec) -> None:
    """Score against the single target identity per phase, including repeated displays."""
    targets: dict[str, str] = {}
    timing = run_spec.attentional_blink
    for phase in RECALL_QUESTION_PHASES.values():
        events = [event for event in run_spec.stimulus_sequence if event.phase == phase]
        expected_count = (
            timing.target_count - int(phase == "t2" and timing.omit_first_t2)
            if isinstance(timing, AttentionalBlinkStreamRunSpec) else 1
        )
        values = {event.text for event in events}
        if len(events) != expected_count or len(values) != 1 or None in values:
            raise CompileError("Target number recall requires one unique T1 and T2 per burst.")
        value = values.pop()
        assert value is not None
        targets[phase] = value
    for step in module.steps:
        for question in step.questions:
            target_phase = RECALL_QUESTION_PHASES.get(question.question_id)
            if target_phase is None:
                continue
            expected = targets[target_phase]
            if question.kind == TaskQuestionKind.SHORT_TEXT:
                question.correct_text = expected
                continue
            if (question.kind != TaskQuestionKind.SINGLE_CHOICE
                    or not any(option.selectable and option.option_id == expected
                               for option in question.options)):
                raise CompileError(
                    f"Recall question '{question.question_id}' must offer the presented "
                    f"target '{expected}' as a single-choice option or use a short-text answer."
                )
            for option in question.options:
                if option.selectable:
                    option.correct = option.option_id == expected
                    option.score = float(option.correct)


def condition_tasks_replace_start_gate(
    condition: Condition,
    *,
    block_index: int,
    block_count: int,
    global_order_index: int = 0,
) -> bool:
    """Return whether an applicable pre-task explicitly serves as the start gate."""

    return any(
        binding.replaces_condition_start_gate
        and _binding_applies(
            binding,
            block_index=block_index,
            block_count=block_count,
            global_order_index=global_order_index,
        )
        for binding in condition.pre_task_bindings
    )


def _binding_applies(
    binding: TaskBinding,
    *,
    block_index: int,
    block_count: int,
    global_order_index: int = 0,
    stream_group_index: int | None = None,
    stream_group_count: int | None = None,
) -> bool:
    if binding.occurrence == TaskOccurrence.EVERY_ENTRY:
        return True
    if binding.occurrence == TaskOccurrence.FIRST_OCCURRENCE:
        return block_index == 0
    if binding.occurrence == TaskOccurrence.FIRST_SESSION_ENTRY:
        return global_order_index == 0
    if binding.occurrence == TaskOccurrence.FIRST_STREAM_GROUP_ENTRY:
        if stream_group_index is None:
            raise CompileError("First stream-group tasks require a compiled masking group.")
        return stream_group_index == 0
    if binding.occurrence == TaskOccurrence.LAST_STREAM_GROUP_ENTRY:
        if stream_group_index is None or stream_group_count is None:
            raise CompileError("Last stream-group tasks require a compiled masking group.")
        return stream_group_index == stream_group_count - 1
    return block_index == block_count - 1


def _compile_backward_counting(
    module: TaskModule,
    *,
    inputs: TaskCompilationInputs,
    condition: Condition,
    phase: TaskPhase,
    block_index: int,
    block_count: int,
    global_order_index: int,
    session_seed: int,
    run_id: str,
    run_spec: RunSpec | None,
) -> BackwardCountingSpec | None:
    config = module.backward_counting
    if config is None:
        return None
    if module.steps or module.repeat_count != 1:
        raise CompileError("Backward-counting modules generate their own steps and run once.")
    # Revalidate mutable document data before generating screens from it.
    try:
        config = BackwardCountingConfig.model_validate(config.model_dump())
    except ValueError as exc:
        raise CompileError(f"Invalid backward-counting settings: {exc}") from exc
    source = config
    if config.role != BackwardCountingRole.BASELINE:
        expected_phase = (
            TaskPhase.PRE_CONDITION if config.role == BackwardCountingRole.LOAD_START
            else TaskPhase.POST_CONDITION
        )
        if phase != expected_phase:
            raise CompileError(
                f"Backward-counting {config.role.value} requires {expected_phase.value}."
            )
        modules = inputs.modules
        matched: dict[BackwardCountingRole, list[BackwardCountingConfig]] = {
            BackwardCountingRole.LOAD_START: [], BackwardCountingRole.LOAD_REPORT: [],
        }
        for bindings, required_role in (
            (condition.pre_task_bindings, BackwardCountingRole.LOAD_START),
            (condition.post_task_bindings, BackwardCountingRole.LOAD_REPORT),
        ):
            applicable = [binding for binding in bindings if _binding_applies(
                binding, block_index=block_index, block_count=block_count,
                global_order_index=global_order_index,
            )]
            for index, binding in enumerate(applicable):
                linked_module = modules.get(binding.task_id)
                linked = linked_module.backward_counting if linked_module else None
                if linked is None or linked.link_id != config.link_id:
                    continue
                if linked.role == required_role:
                    matched[required_role].append(linked)
                    boundary_index = (
                        len(applicable) - 1
                        if required_role == BackwardCountingRole.LOAD_START else 0
                    )
                    if index != boundary_index:
                        raise CompileError(
                            "Backward-counting start must be the last pre-task and "
                            "its report must be the first post-task."
                        )
        if any(len(matches) != 1 for matches in matched.values()):
            raise CompileError(
                f"Backward-counting link '{config.link_id}' requires exactly one "
                "applicable pre-condition start and post-condition report per run."
            )
        source = matched[BackwardCountingRole.LOAD_START][0]
        try:
            source = BackwardCountingConfig.model_validate(source.model_dump())
        except ValueError as exc:
            raise CompileError(f"Invalid backward-counting start settings: {exc}") from exc
        if run_spec is None:
            raise CompileError("Concurrent backward counting requires a compiled FPVS run.")
    payload = source.model_dump()
    payload["role"] = config.role
    if config.role != BackwardCountingRole.BASELINE:
        assert run_spec is not None
        payload["duration_seconds"] = run_spec.display.total_frames / run_spec.display.refresh_hz
    seed_payload = f"backward-counting:{session_seed}:{run_id}:{config.link_id}".encode()
    seed = int.from_bytes(hashlib.sha256(seed_payload).digest()[:8], "big")
    payload["start_number"] = random.Random(seed).randint(source.start_min, source.start_max)
    try:
        return BackwardCountingSpec.model_validate(payload)
    except ValueError as exc:
        raise CompileError(f"Invalid compiled backward-counting settings: {exc}") from exc


def _modifier_provenance(modifier: ConditionModifier) -> ModifierProvenance:
    return ModifierProvenance(
        modifier_id=modifier.modifier_id, name=modifier.name, kind=modifier.kind,
    )


def resolve_modifier_baseline(
    project: ProjectFile, selected_conditions: list[Condition],
) -> list[ConditionModifier]:
    """Collect one compatible session requirement, without changing authored bindings."""
    try:
        validate_condition_modifiers(project)
    except ValueError as exc:
        raise CompileError(str(exc)) from exc
    selected = {condition.condition_id for condition in selected_conditions}
    requested = [modifier for modifier in project.condition_modifiers
                 if modifier.baseline_task_id and selected.intersection(
                     modifier_condition_ids(project, modifier.modifier_id))]
    if not requested:
        return []
    modules = {module.task_id: module for module in project.task_modules}
    signatures = set()
    for modifier in requested:
        assert modifier.baseline_task_id is not None
        baseline = modules[modifier.baseline_task_id].backward_counting
        assert baseline is not None
        signatures.add((baseline.subtraction_step, baseline.duration_seconds,
                        baseline.start_min, baseline.start_max,
                        baseline.instructions, baseline.endpoint_prompt))
        starts = [modules[task_id].backward_counting for task_id in modifier.pre_task_ids]
        if not any(config is not None and config.role == BackwardCountingRole.LOAD_START
                   and config.subtraction_step == baseline.subtraction_step for config in starts):
            raise CompileError(
                f"Modifier '{modifier.name}' baseline and load subtraction must match."
            )
    if len(signatures) != 1:
        names = ", ".join(modifier.name for modifier in requested)
        raise CompileError(
            f"Conflicting counting baseline requirements: {names}. Match their settings."
        )
    for condition in selected_conditions:
        for binding in [*condition.pre_task_bindings, *condition.post_task_bindings]:
            task = modules.get(binding.task_id)
            config = task.backward_counting if task else None
            if config is not None and config.role == BackwardCountingRole.BASELINE:
                assert task is not None
                raise CompileError(
                    f"Legacy baseline '{task.name}' overlaps the requested modifier baseline; "
                    "explicitly remove or group that baseline before running this selection."
                )
    return requested


def compile_modifier_baseline(
    project: ProjectFile, requirements: list[ConditionModifier], *, condition: Condition,
    session_seed: int, run_id: str, project_root: Path | None,
    inputs: TaskCompilationInputs | None = None,
) -> TaskModuleSpec:
    if inputs is None:
        inputs = TaskCompilationInputs(project, project_root)
    owner = requirements[0]
    assert owner.baseline_task_id is not None
    module = inputs.modules[owner.baseline_task_id]
    counting = _compile_backward_counting(
        module, inputs=inputs, condition=condition, phase=TaskPhase.PRE_CONDITION,
        block_index=0, block_count=1, global_order_index=0, session_seed=session_seed,
        run_id=run_id, run_spec=None,
    )
    provenance = _modifier_provenance(owner).model_copy(update={
        "session_baseline": True,
        "requested_modifier_ids": [modifier.modifier_id for modifier in requirements],
    })
    return _compile_task_module(
        module, phase=TaskPhase.PRE_CONDITION, occurrence=TaskOccurrence.FIRST_SESSION_ENTRY,
        random_seed=_task_seed(session_seed=session_seed, run_id=run_id,
                              phase=TaskPhase.PRE_CONDITION, binding_index=0,
                              task_id=module.task_id),
        inputs=inputs, counting_spec=counting, modifier=provenance,
    )


def _compile_image_memory(
    module: TaskModule, *, inputs: TaskCompilationInputs, condition: Condition, phase: TaskPhase,
    block_index: int, block_count: int, global_order_index: int,
    session_seed: int, run_id: str,
) -> tuple[ImageMemorySpec | None, list[TaskStep] | None]:
    config = module.image_memory
    if config is None:
        return None, None
    expected_phase = (TaskPhase.PRE_CONDITION if config.role == ImageMemoryRole.STUDY
                      else TaskPhase.POST_CONDITION)
    if phase != expected_phase:
        raise CompileError(f"Image-memory {config.role.value} requires {expected_phase.value}.")
    pair_key = (condition.condition_id, run_id, config.link_id, block_index, block_count,
                global_order_index, session_seed)
    if pair_key not in inputs.memory_pairs:
        inputs.memory_pairs[pair_key] = _prepare_image_memory_pair(
            inputs, condition, link_id=config.link_id, block_index=block_index,
            block_count=block_count, global_order_index=global_order_index,
            session_seed=session_seed, run_id=run_id,
        )
    pair = inputs.memory_pairs[pair_key]
    original = pair.study if config.role == ImageMemoryRole.STUDY else pair.recognition
    order = (pair.spec.study_order if config.role == ImageMemoryRole.STUDY
             else pair.spec.recognition_order)
    item_map = {item.item_id: item for item in original.items}
    realized_items = []
    for item_id, slot in zip(order, original.items, strict=True):
        geometry = (
            slot.model_dump(include={"x", "y", "width", "height", "unit"})
            if original.layout_mode == TaskLayoutMode.EXACT else {}
        )
        realized_items.append(item_map[item_id].model_copy(update=geometry, deep=True))
    realized = original.model_copy(update={
        "items": realized_items,
        "randomize_options": False,
    }, deep=True)
    return pair.spec.model_copy(update={"role": config.role}, deep=True), [realized]


def _prepare_image_memory_pair(
    inputs: TaskCompilationInputs, condition: Condition, *, link_id: str,
    block_index: int, block_count: int, global_order_index: int,
    session_seed: int, run_id: str,
) -> _ImageMemoryPair:
    modules = inputs.modules
    linked: dict[ImageMemoryRole, TaskModule] = {}
    for bindings, role in ((condition.pre_task_bindings, ImageMemoryRole.STUDY),
                           (condition.post_task_bindings, ImageMemoryRole.RECOGNITION)):
        applicable = [binding for binding in bindings if _binding_applies(
            binding, block_index=block_index, block_count=block_count,
            global_order_index=global_order_index,
        )]
        for index, binding in enumerate(applicable):
            candidate = modules.get(binding.task_id)
            if candidate is None or candidate.image_memory is None:
                continue
            if (candidate.image_memory.link_id != link_id
                    or candidate.image_memory.role != role):
                continue
            if role in linked:
                raise CompileError(
                    "Image memory requires exactly one linked study and recognition."
                )
            linked[role] = candidate
            expected_index = len(applicable) - 1 if role == ImageMemoryRole.STUDY else 0
            if index != expected_index:
                raise CompileError(
                    "Memory study must be the last pre-task and recognition first post-task."
                )
    if set(linked) != {ImageMemoryRole.STUDY, ImageMemoryRole.RECOGNITION}:
        raise CompileError("Image memory requires one linked study and recognition per entry.")
    study_module, report_module = linked[ImageMemoryRole.STUDY], linked[ImageMemoryRole.RECOGNITION]
    try:
        validate_image_memory_modules(study_module, report_module)
    except ValueError as exc:
        raise CompileError(str(exc)) from exc
    study, report = study_module.steps[0], report_module.steps[0]
    targets = [item.item_id for item in study.items]
    foils = [item.item_id for item in report.items if item.correct is False]
    image_paths: dict[str, str] = {}
    hashes: dict[tuple[ImageMemoryRole, str], str] = {}
    for role, task in linked.items():
        for item in task.steps[0].items:
            if item.image_path is None:
                raise CompileError("Remember four images requires actual target and foil images.")
            hashes[(role, item.item_id)] = inputs.asset_hash(task.task_id, item.image_path)
            if role == ImageMemoryRole.RECOGNITION:
                image_paths[item.item_id] = item.image_path
    if any(hashes[(ImageMemoryRole.STUDY, target)] !=
           hashes[(ImageMemoryRole.RECOGNITION, target)] for target in targets):
        raise CompileError("Memory targets must contain identical images in study and recognition.")
    if len({hashes[(ImageMemoryRole.RECOGNITION, item.item_id)] for item in report.items}) != 8:
        raise CompileError("Memory targets and foils must be eight distinct image files.")
    seed_data = f"image-memory:{session_seed}:{run_id}:{link_id}".encode()
    seed = int.from_bytes(hashlib.sha256(seed_data).digest()[:8], "big")
    rng = random.Random(seed)
    study_order = list(targets)
    recognition_order = [item.item_id for item in report.items]
    rng.shuffle(study_order)
    rng.shuffle(recognition_order)
    spec = ImageMemorySpec(
        role=ImageMemoryRole.STUDY, link_id=link_id, target_item_ids=targets, foil_item_ids=foils,
        study_order=study_order, recognition_order=recognition_order, image_paths=image_paths,
        random_seed=seed, study_duration_seconds=study.duration_seconds,
    )
    return _ImageMemoryPair(study, report, spec)


def _task_seed(
    *,
    session_seed: int,
    run_id: str,
    phase: TaskPhase,
    binding_index: int,
    task_id: str,
) -> int:
    payload = f"{session_seed}:{run_id}:{phase.value}:{binding_index}:{task_id}".encode()
    return int.from_bytes(hashlib.sha256(payload).digest()[:8], "big") % (2**31)


def _compile_task_module(
    module: TaskModule,
    *,
    phase: TaskPhase,
    occurrence: TaskOccurrence,
    random_seed: int,
    inputs: TaskCompilationInputs,
    counting_spec: BackwardCountingSpec | None = None,
    memory_spec: ImageMemorySpec | None = None,
    source_steps: list[TaskStep] | None = None,
    modifier: ModifierProvenance | None = None,
    post_question_context: PostQuestionnaireContext | None = None,
) -> TaskModuleSpec:
    if module.simple_post_questions and post_question_context is None:
        raise CompileError(
                "Post-condition Questions require the original compiled assignment context."
            )
    rng = random.Random(random_seed)
    if source_steps is None:
        source_steps = backward_counting_steps(counting_spec) if counting_spec else module.steps
    steps = [
        _compile_task_step(
            step,
            task_id=module.task_id,
            random_seed=rng.randrange(2**31),
            inputs=inputs,
        )
        for step in source_steps
    ]
    return TaskModuleSpec(
        task_id=module.task_id,
        name=module.name,
        phase=phase,
        occurrence=occurrence,
        random_seed=random_seed,
        repeat_count=module.repeat_count,
        steps=steps,
        backward_counting=counting_spec,
        image_memory=memory_spec,
        modifier=modifier,
        post_question_context=post_question_context,
    )


def _compile_task_step(
    step: TaskStep,
    *,
    task_id: str,
    random_seed: int,
    inputs: TaskCompilationInputs,
) -> TaskStepSpec:
    check_compilation_cancelled()
    rng = random.Random(random_seed)
    items = [item.model_copy(deep=True) for item in step.items]
    for item in items:
        if item.image_path is not None:
            inputs.asset(task_id, item.image_path)
    if step.randomize_options:
        rng.shuffle(items)
    if step.randomize_positions:
        selectable = [item for item in items if item.selectable]
        slots = [(item.x, item.y, item.unit) for item in selectable]
        rng.shuffle(selectable)
        for item, (x, y, unit) in zip(selectable, slots, strict=True):
            item.x, item.y, item.unit = x, y, unit
        stationary = [item for item in items if not item.selectable]
        items = stationary + selectable

    questions = []
    question_option_orders: dict[str, list[str]] = {}
    for question in step.questions:
        options = [option.model_copy(deep=True) for option in question.options]
        for option in options:
            if option.image_path is not None:
                inputs.asset(task_id, option.image_path)
        if question.randomize_options or step.randomize_options:
            rng.shuffle(options)
        questions.append(question.model_copy(update={"options": options}, deep=True))
        question_option_orders[question.question_id] = [
            option.option_id for option in options
        ]

    payload = step.model_dump(exclude={"screen_designs"})
    payload.update(
        {
            "items": items,
            "questions": questions,
            "random_seed": random_seed,
            "realized_item_order": [item.item_id for item in items],
            "realized_question_option_orders": question_option_orders,
        }
    )
    return TaskStepSpec.model_validate(payload)


def _validate_task_asset(
    *,
    task_id: str,
    image_path: str,
    project_root: Path | None,
) -> Path:
    path = PurePosixPath(image_path)
    required_prefix = ("stimuli", "task-assets", task_id)
    if path.parts[:3] != required_prefix or len(path.parts) < 4:
        raise CompileError(
            f"Task '{task_id}' image assets must live beneath "
            f"'stimuli/task-assets/{task_id}/': {image_path}"
        )
    if path.suffix.lower() not in SUPPORTED_TASK_IMAGE_SUFFIXES:
        raise CompileError(
            f"Task '{task_id}' uses unsupported image extension '{path.suffix}': {image_path}"
        )
    if project_root is None:
        raise CompileError(
            f"Task '{task_id}' contains image assets, so project_root is required for compilation."
        )
    try:
        resolved = resolve_project_relative_path(project_root, image_path)
    except ValueError as exc:
        raise CompileError(f"Unsafe task asset path '{image_path}': {exc}") from exc
    if not resolved.is_file():
        raise CompileError(f"Task asset is missing or is not a file: {image_path}")
    return resolved
