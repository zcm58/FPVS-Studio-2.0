"""Focused tests for the scope-aware repository verification driver."""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from tests.platform_adapters import set_module_platform
from tests.qt_test_registry import requested_registered_qt_files

PROJECT_ROOT = Path(__file__).resolve().parents[2]
VERIFY_PATH = PROJECT_ROOT / ".agents" / "scripts" / "verify.py"
VERIFY_SPEC = importlib.util.spec_from_file_location("studio_agent_verify", VERIFY_PATH)
assert VERIFY_SPEC is not None and VERIFY_SPEC.loader is not None
verify = importlib.util.module_from_spec(VERIFY_SPEC)
sys.modules[VERIFY_SPEC.name] = verify
VERIFY_SPEC.loader.exec_module(verify)


def _scope(
    *,
    name: str = "repo",
    tests: tuple[str, ...] = (),
    full_tests: tuple[str, ...] = (),
    include: tuple[str, ...] = ("**/*.py",),
) -> object:
    return verify.VerificationScope(
        name=name,
        checks=(),
        tests=tests,
        full_tests=full_tests,
        include=include,
        manual_smoke=(),
    )


def test_native_powershell_wrapper_resolves_environment_and_driver(tmp_path):
    powershell = shutil.which("pwsh") or shutil.which("powershell")
    if powershell is None:
        pytest.skip("PowerShell is required for the native wrapper integration check")
    result = subprocess.run(
        [powershell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
         str(PROJECT_ROOT / "scripts/verify.ps1"), "-CheckConfig"],
        cwd=tmp_path, capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "Verification config passed" in result.stdout


@pytest.mark.parametrize("platform,suffix", [
    ("win32", "Scripts/python.exe"), ("darwin", "bin/python"), ("linux", "bin/python"),
])
def test_resolve_repo_python_prefers_venv310_then_venv(monkeypatch, tmp_path, platform, suffix):
    set_module_platform(monkeypatch, verify, platform)
    venv_python = tmp_path / ".venv" / suffix
    venv_python.parent.mkdir(parents=True)
    venv_python.touch()
    assert verify.resolve_repo_python(tmp_path) == venv_python.resolve()

    preferred_python = tmp_path / ".venv3.10" / suffix
    preferred_python.parent.mkdir(parents=True)
    preferred_python.touch()
    assert verify.resolve_repo_python(tmp_path) == preferred_python.resolve()



def test_resolve_repo_python_keeps_posix_virtual_environment_symlink(monkeypatch, tmp_path):
    set_module_platform(monkeypatch, verify, "darwin")
    base_python = tmp_path / "base-python"
    base_python.touch()
    venv_python = tmp_path / ".venv3.10" / "bin" / "python"
    venv_python.parent.mkdir(parents=True)
    try:
        venv_python.symlink_to(base_python)
    except OSError:
        pytest.skip("Creating symlinks requires Windows permission")

    selected = verify.resolve_repo_python(tmp_path)

    assert selected == venv_python.absolute()
    assert selected != base_python
    assert selected.is_symlink()


@pytest.mark.parametrize("platform,foreign", [
    ("win32", "bin/python"), ("darwin", "Scripts/python.exe"),
])
def test_resolve_repo_python_ignores_foreign_environment(monkeypatch, tmp_path, platform, foreign):
    set_module_platform(monkeypatch, verify, platform)
    monkeypatch.setattr(verify.sys, "version_info", (3, 10))
    wrong_host = tmp_path / ".venv3.10" / foreign
    wrong_host.parent.mkdir(parents=True)
    wrong_host.touch()
    assert verify.resolve_repo_python(tmp_path) == Path(sys.executable).absolute()


@pytest.mark.parametrize("tier", ["precommit", "full"])
def test_repo_type_checks_keep_windows_primary_and_check_mac_adapters(tier):
    commands = verify.build_commands(
        _scope(), tier=tier, python=Path("python"), powershell="pwsh", changed=(),
    )
    types = [command for command in commands if "mypy" in command]
    assert types == [
        ["python", "-m", "mypy", "--platform", "win32", "src"],
        ["python", "-m", "mypy", "--platform", "darwin", "--follow-imports=silent",
         *verify.MACOS_TYPE_TARGETS],
    ]


def test_mac_focused_checks_secondary_adapter_types_without_qt():
    commands = verify.build_commands(
        _scope(name="macos"), tier="focused", python=Path("python"),
        powershell="pwsh", changed=(),
    )
    assert commands == [verify._macos_type_command(Path("python"))]


def test_validate_config_rejects_qt_test_only_from_local_bundle(tmp_path: Path) -> None:
    qt_test = tmp_path / "tests" / "gui" / "test_window.py"
    qt_test.parent.mkdir(parents=True)
    qt_test.write_text("def test_placeholder(): pass\n", encoding="utf-8")
    registry = tmp_path / "tests" / "qt_test_files.txt"
    registry.write_text("tests/gui/test_window.py\n", encoding="utf-8")

    local_scope = _scope(
        name="gui",
        tests=("tests/gui/test_window.py",),
        include=("tests/gui/**",),
    )
    assert verify.validate_config(
        {"gui": local_scope}, registry, repo_root=tmp_path
    ) == ["gui: focused local bundle includes Qt test: tests/gui/test_window.py"]

    full_only_scope = _scope(
        name="gui",
        full_tests=("tests/gui/test_window.py",),
        include=("tests/gui/**",),
    )
    assert verify.validate_config(
        {"gui": full_only_scope}, registry, repo_root=tmp_path
    ) == []



def test_changed_files_excludes_deletions_and_retains_existing_changes(tmp_path: Path) -> None:
    git = shutil.which("git")
    if git is None:
        pytest.skip("Git is required to inspect worktree changes")
    repo_root = tmp_path / "worktree"
    repo_root.mkdir()
    hooks_dir = tmp_path / "empty-hooks"
    hooks_dir.mkdir()

    def run_git(*arguments: str) -> None:
        subprocess.run(
            [git, "-c", "user.name=Verification Test", "-c", "user.email=verify@example.invalid",
             "-c", "commit.gpgsign=false", "-c", f"core.hooksPath={hooks_dir}", *arguments],
            cwd=repo_root, check=True, capture_output=True, text=True, encoding="utf-8",
        )

    run_git("init", "--quiet")
    for name in (
        "staged_deleted.py", "unstaged_deleted.py", "staged_changed.py", "unstaged_changed.py",
        "unchanged.py",
    ):
        (repo_root / name).write_text("value = 1\n", encoding="utf-8")
    run_git("add", ".")
    run_git("commit", "--quiet", "-m", "Initial test files")

    (repo_root / "staged_deleted.py").unlink()
    run_git("add", "--", "staged_deleted.py")
    (repo_root / "unstaged_deleted.py").unlink()
    (repo_root / "staged_changed.py").write_text("value = 2\n", encoding="utf-8")
    (repo_root / "staged_added.py").write_text("value = 3\n", encoding="utf-8")
    run_git("add", "--", "staged_changed.py", "staged_added.py")
    (repo_root / "unstaged_changed.py").write_text("value = 4\n", encoding="utf-8")
    (repo_root / "untracked.py").write_text("value = 5\n", encoding="utf-8")

    assert verify.changed_files(repo_root) == (
        "staged_added.py", "staged_changed.py", "unstaged_changed.py", "untracked.py",
    )


def test_precommit_lints_changed_python_and_runs_only_safe_unit_tests() -> None:
    plugin_name = "pytest" + "qt.plugin"
    commands = verify.build_commands(
        _scope(),
        tier="precommit",
        python=Path("python.exe"),
        powershell="pwsh",
        changed=("src/fpvs_studio/core/models.py", "docs/README.md"),
    )

    assert [
        "python.exe",
        "-m",
        "ruff",
        "check",
        "src/fpvs_studio/core/models.py",
    ] in commands
    pytest_command = next(command for command in commands if "pytest" in command)
    targets = pytest_command[pytest_command.index("-q") + 1:]
    registry = verify.read_qt_registry(verify.load_scopes()[1])
    unit_files = {
        path.relative_to(PROJECT_ROOT).as_posix()
        for path in (PROJECT_ROOT / "tests/unit").rglob("test_*.py")
    }
    assert set(targets) == unit_files - registry
    assert not requested_registered_qt_files(
        pytest_command[3:], repo_root=PROJECT_ROOT, registry=registry,
    )
    assert "--allow-qt-tests" not in pytest_command
    assert plugin_name not in pytest_command
    assert "xdist.plugin" not in pytest_command
    assert "--max-worker-restart=0" not in pytest_command
    assert "-n" not in pytest_command
    assert "--durations=20" in pytest_command


@pytest.mark.parametrize("tier", ["focused", "precommit"])
def test_non_qt_tiers_can_distribute_tests_by_file(tier: str) -> None:
    commands = verify.build_commands(
        _scope(tests=("tests/unit/test_verification_driver.py",)),
        tier=tier,
        python=Path("python.exe"),
        powershell="pwsh",
        changed=(),
        workers=4,
        durations=7,
    )

    command = next(command for command in commands if "pytest" in command)
    assert command[command.index("xdist.plugin") - 1] == "-p"
    assert command[command.index("-n") + 1] == "4"
    assert "--dist=loadfile" in command
    assert "--max-worker-restart=0" in command
    assert "--durations=7" in command
    assert "--disable-plugin-autoload" in command
    assert "--allow-qt-tests" not in command


def test_run_commands_stops_after_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    observed: list[object] = []

    class _Result:
        returncode = 3

    def _fail(command: object, **_kwargs: object) -> _Result:
        observed.append(command)
        return _Result()

    monkeypatch.setattr(verify.subprocess, "run", _fail)

    assert verify.run_commands([["first"], ["second"]], list_only=False) == 3
    assert observed == [["first"]]


def test_safe_commands_do_not_inherit_qt_opt_in(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observed_environments: list[dict[str, str]] = []

    class _Result:
        returncode = 0

    def _record_run(
        _command: object, *, cwd: Path, check: bool, env: dict[str, str]
    ) -> _Result:
        assert cwd == verify.REPO_ROOT
        assert check is False
        observed_environments.append(env)
        return _Result()

    monkeypatch.setenv(verify.QT_OPT_IN_ENV, "1")
    monkeypatch.setattr(verify.subprocess, "run", _record_run)

    assert verify.run_commands(
        [["python.exe", "-m", "pytest", "tests/unit"]], list_only=False
    ) == 0
    assert verify.QT_OPT_IN_ENV not in observed_environments[0]

    assert verify.run_commands(
        [["python.exe", "-m", "pytest", "--allow-qt-tests", "tests/gui"]],
        list_only=False,
    ) == 0
    assert observed_environments[1][verify.QT_OPT_IN_ENV] == "1"


def test_repo_full_runs_one_qt_enabled_pytest_command() -> None:
    plugin_name = "pytest" + "qt.plugin"
    commands = verify.build_commands(
        _scope(),
        tier="full",
        python=Path("python.exe"),
        powershell="pwsh",
        changed=(),
    )

    pytest_commands = [command for command in commands if "pytest" in command]
    assert len(pytest_commands) == 1
    assert "--allow-qt-tests" in pytest_commands[0]
    assert plugin_name in pytest_commands[0]
    assert ["python.exe", "-m", "ruff", "check", "."] in commands
    assert ["python.exe", "-m", "mypy", "--platform", "win32", "src"] in commands
    assert verify._macos_type_command(Path("python.exe")) in commands


def test_gui_focused_skips_qt_while_gui_full_uses_registered_tree() -> None:
    gui_scope = _scope(
        name="gui",
        full_tests=("tests/gui",),
        include=("src/fpvs_studio/gui/**", "tests/gui/**"),
    )

    focused = verify.build_commands(
        gui_scope,
        tier="focused",
        python=Path("python.exe"),
        powershell="pwsh",
        changed=(),
    )
    full = verify.build_commands(
        gui_scope,
        tier="full",
        python=Path("python.exe"),
        powershell="pwsh",
        changed=(),
    )

    assert focused == []
    assert len(full) == 1
    assert full[0][-1] == "tests/gui"
    assert "--allow-qt-tests" in full[0]


def test_scoped_full_adds_full_tests_once_in_configured_order() -> None:
    scope = _scope(
        name="gui",
        tests=("tests/shared.py", "tests/focused.py"),
        full_tests=("tests/focused.py", "tests/gui"),
    )

    focused = verify.build_commands(
        scope,
        tier="focused",
        python=Path("python.exe"),
        powershell="pwsh",
        changed=(),
    )
    full = verify.build_commands(
        scope,
        tier="full",
        python=Path("python.exe"),
        powershell="pwsh",
        changed=(),
    )

    assert focused[0][-2:] == ["tests/shared.py", "tests/focused.py"]
    assert full[0][-3:] == [
        "tests/shared.py",
        "tests/focused.py",
        "tests/gui",
    ]


def test_parser_accepts_full_and_rejects_legacy_full_ci() -> None:
    scopes = {"repo": _scope()}

    assert verify.parse_args(
        scopes, ["--scope", "repo", "--tier", "full"]
    ).tier == "full"
    with pytest.raises(SystemExit):
        verify.parse_args(scopes, ["--scope", "repo", "--tier", "full-ci"])


@pytest.mark.parametrize(
    "arguments", [["--workers", "0"], ["--workers", "-1"], ["--durations", "-1"]],
)
def test_parser_rejects_invalid_test_run_limits(arguments: list[str]) -> None:
    with pytest.raises(SystemExit):
        verify.parse_args({"repo": _scope()}, ["--scope", "repo", *arguments])


def test_parser_accepts_workers_and_all_durations() -> None:
    args = verify.parse_args(
        {"repo": _scope()}, ["--scope", "repo", "--workers", "4", "--durations", "0"],
    )

    assert args.workers == 4
    assert args.durations == 0


@pytest.mark.parametrize("list_arguments", [[], ["--list"]])
def test_full_rejects_parallel_workers_before_building_commands(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    list_arguments: list[str],
) -> None:
    def _unexpected_build(*_args: object, **_kwargs: object) -> None:
        pytest.fail("parallel full runs must fail before constructing commands")

    monkeypatch.setattr(verify, "build_commands", _unexpected_build)

    assert verify.main(
        ["--scope", "repo", "--tier", "full", "--workers", "2", *list_arguments]
    ) == 2
    assert "full requires --workers=1" in capsys.readouterr().err


def test_parallel_dependency_error_names_selected_interpreter_requirement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _Result:
        returncode = 1

    observed: list[object] = []

    def _missing(command: object, **_kwargs: object) -> _Result:
        observed.append(command)
        return _Result()

    monkeypatch.setattr(verify.subprocess, "run", _missing)

    with pytest.raises(RuntimeError, match="parallel tests require pytest-xdist"):
        verify._require_parallel_dependency(Path("selected-python.exe"))
    assert observed == [["selected-python.exe", "-c", "import xdist.plugin"]]


@pytest.mark.parametrize("list_only", [False, True])
def test_parallel_dependency_checked_only_for_actual_runs(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    list_only: bool,
) -> None:
    checked: list[Path] = []
    ran: list[object] = []

    def _missing(python: Path) -> None:
        checked.append(python)
        raise RuntimeError("parallel tests require pytest-xdist")

    def _record(commands: object, **_kwargs: object) -> int:
        ran.append(commands)
        return 0

    monkeypatch.setattr(verify, "resolve_repo_python", lambda: Path("python.exe"))
    monkeypatch.setattr(verify, "resolve_powershell", lambda: "pwsh")
    monkeypatch.setattr(verify, "changed_files", lambda: ())
    monkeypatch.setattr(verify, "_require_parallel_dependency", _missing)
    monkeypatch.setattr(verify, "run_commands", _record)
    arguments = ["--scope", "repo", "--workers", "2"]
    if list_only:
        arguments.append("--list")

    assert verify.main(arguments) == (0 if list_only else 2)
    assert checked == ([] if list_only else [Path("python.exe")])
    assert bool(ran) is list_only
    if not list_only:
        assert "parallel tests require pytest-xdist" in capsys.readouterr().err


def test_powershell_wrapper_forwards_worker_and_duration_options() -> None:
    wrapper = (PROJECT_ROOT / "scripts/verify.ps1").read_text(encoding="utf-8")

    assert "[int]$Workers = 1" in wrapper
    assert "[int]$Durations = 20" in wrapper
    assert '@("--workers", $Workers.ToString(), "--durations", $Durations.ToString())' in wrapper


def test_full_requires_explicit_visible_qt_environment(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv(verify.QT_OPT_IN_ENV, raising=False)
    monkeypatch.delenv(verify.QT_PLATFORM_ENV, raising=False)

    assert verify.main(["--scope", "repo", "--tier", "full"]) == 2
    assert f"full requires {verify.QT_OPT_IN_ENV}=1" in capsys.readouterr().err

    monkeypatch.setenv(verify.QT_OPT_IN_ENV, "1")
    monkeypatch.setenv(verify.QT_PLATFORM_ENV, "offscreen")

    assert verify.main(["--scope", "repo", "--tier", "full"]) == 2
    assert "full requires a visible Qt environment" in capsys.readouterr().err


def test_full_runs_after_visible_qt_opt_in(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observed: dict[str, object] = {}
    monkeypatch.setenv(verify.QT_OPT_IN_ENV, "1")
    monkeypatch.delenv(verify.QT_PLATFORM_ENV, raising=False)
    monkeypatch.setattr(verify, "resolve_repo_python", lambda: Path("python.exe"))
    monkeypatch.setattr(verify, "resolve_powershell", lambda: "pwsh")
    monkeypatch.setattr(verify, "changed_files", lambda: ())

    def _record_commands(commands: object, *, list_only: bool) -> int:
        observed["commands"] = commands
        observed["list_only"] = list_only
        return 0

    monkeypatch.setattr(verify, "run_commands", _record_commands)

    assert verify.main(["--scope", "repo", "--tier", "full"]) == 0
    assert observed["list_only"] is False
    assert observed["commands"]


def test_full_list_is_safe_without_environment_opt_in(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observed: dict[str, object] = {}
    monkeypatch.delenv(verify.QT_OPT_IN_ENV, raising=False)
    monkeypatch.setenv(verify.QT_PLATFORM_ENV, "offscreen")
    monkeypatch.setattr(verify, "resolve_repo_python", lambda: Path("python.exe"))
    monkeypatch.setattr(verify, "resolve_powershell", lambda: "pwsh")
    monkeypatch.setattr(verify, "changed_files", lambda: ())

    def _record_commands(commands: object, *, list_only: bool) -> int:
        observed["commands"] = commands
        observed["list_only"] = list_only
        return 0

    monkeypatch.setattr(verify, "run_commands", _record_commands)

    assert verify.main(["--scope", "repo", "--tier", "full", "--list"]) == 0
    assert observed["list_only"] is True
    assert observed["commands"]


def test_checked_in_verification_config_is_valid() -> None:
    scopes, registry = verify.load_scopes()

    assert set(scopes) == {
        "compiler",
        "core",
        "data-sharing",
        "docs",
        "engine",
        "gui",
        "library",
        "macos",
        "packaging",
        "preprocessing",
        "project-io",
        "repo",
        "runtime",
        "triggers",
        "updates",
    }
    assert "tests/unit/test_qt_test_registry.py" in scopes["repo"].tests
    assert scopes["gui"].full_tests == (
        "tests/gui",
        "tests/unit/test_document_conditions.py",
        "tests/unit/test_document_summary_refresh.py",
    )
    assert "tests/unit/test_library_client.py" in scopes["library"].tests
    assert "tests/unit/test_library_cache.py" in scopes["library"].tests
    assert "tests/unit/test_library_credentials.py" in scopes["library"].tests
    assert "tests/unit/test_library_publish.py" in scopes["library"].tests
    assert "tests/unit/test_library_publish.py" in scopes["project-io"].tests
    assert scopes["macos"].checks == ()
    assert {
        "tests/unit/test_attentional_blink_compiler.py",
        "tests/unit/test_compiler_fixation.py",
        "tests/unit/test_condition_tasks.py",
        "tests/unit/test_preprocessing_import.py",
        "tests/unit/test_template_library.py",
        "tests/unit/test_library_client.py",
        "tests/unit/test_data_sharing_service.py",
        "tests/unit/test_support_reports.py",
        "tests/unit/test_runtime_attentional_blink_report.py",
    } <= set(scopes["macos"].tests)
    assert "tests/unit/test_runtime_launcher.py" not in scopes["macos"].tests
    assert scopes["engine"].full_tests == (
        "tests/integration/test_psychopy_engine.py",
    )
    assert verify.validate_config(scopes, registry) == []


def test_list_without_scope_reports_available_routes(capsys) -> None:
    assert verify.main(["--list"]) == 0

    output = capsys.readouterr().out
    assert "Available verification scopes:" in output
    assert "- repo" in output
    assert "- gui" in output


def test_macos_focused_route_does_not_require_powershell_or_qt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observed: list[list[str]] = []
    monkeypatch.setattr(verify, "resolve_repo_python", lambda: Path("python"))
    monkeypatch.setattr(verify, "changed_files", lambda: ())
    monkeypatch.setattr(
        verify, "resolve_powershell", lambda: pytest.fail("macos focused requires no PowerShell")
    )

    def _record(commands: list[list[str]], *, list_only: bool) -> int:
        assert list_only is False
        observed.extend(commands)
        return 0

    monkeypatch.setattr(verify, "run_commands", _record)

    assert verify.main(["--scope", "macos", "--tier", "focused"]) == 0
    command = next(command for command in observed if "pytest" in command)
    assert "--allow-qt-tests" not in command
    assert "tests/integration/test_macos_native.py" in command
    assert not any("powershell" in part or "pwsh" in part for row in observed for part in row)
