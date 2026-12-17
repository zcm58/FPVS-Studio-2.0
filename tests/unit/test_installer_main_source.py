"""Exercise the operator guard against real repositories and a controlled remote reply."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
ORIGIN = "https://github.com/zcm58/FPVS-Studio-2.0.git"
GUARD = r"""
$nativeGit = (Get-Command git -CommandType Application | Select-Object -First 1).Source
function git {
    if ($args -contains 'ls-remote') {
        $global:LASTEXITCODE = if ($env:TEST_REMOTE_TIP) { 0 } else { 1 }
        if ($env:TEST_REMOTE_TIP) { "$env:TEST_REMOTE_TIP`trefs/heads/main" }
    } else {
        & $nativeGit @args
        $global:LASTEXITCODE = $LASTEXITCODE
    }
}
& ./scripts/assert_installer_main.ps1
"""


@pytest.fixture
def main_checkout(tmp_path):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=tmp_path, text=True).strip()

    git("init", "-b", "main")
    directory = tmp_path / "scripts"
    directory.mkdir()
    for name in ("build_paths.ps1", "assert_installer_main.ps1", "assert_installer_preview.ps1"):
        shutil.copy2(SCRIPTS / name, directory / name)
    git("add", "scripts")
    git(
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=fixture@example.invalid",
        "commit",
        "-m",
        "Packaging fixture",
    )
    git("remote", "add", "origin", ORIGIN)
    return git


@pytest.mark.parametrize(
    "case",
    [
        "main",
        "main-workflow",
        "feature",
        "detached",
        "tracked",
        "staged",
        "untracked",
        "fork",
        "newer-remote",
        "offline",
        "workflow-tag",
        "workflow-fork",
        "workflow-other-sha",
    ],
)
def test_only_live_clean_canonical_main(tmp_path, main_checkout, case):
    shell = shutil.which("powershell.exe") or shutil.which("pwsh")
    if not shell:
        pytest.skip("The installer guard requires PowerShell")
    git = main_checkout
    head = git("rev-parse", "HEAD")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GITHUB_")}
    env["TEST_REMOTE_TIP"] = head
    if case == "feature":
        git("checkout", "-b", "experimental")
    elif case == "detached":
        git("checkout", "--detach", head)
    elif case in {"tracked", "staged"}:
        path = tmp_path / "scripts/build_paths.ps1"
        path.write_text(path.read_text() + "\n# Local edit\n")
        if case == "staged":
            git("add", "scripts")
    elif case == "untracked":
        (tmp_path / "extra.py").write_text("pass\n")
    elif case == "fork":
        git("remote", "set-url", "origin", "https://github.com/example/FPVS-Studio-2.0.git")
    elif case in {"newer-remote", "offline"}:
        git("update-ref", "refs/remotes/origin/main", head)
        env["TEST_REMOTE_TIP"] = "a" * 40 if case == "newer-remote" else ""
    if "workflow" in case:
        env.update(
            GITHUB_ACTIONS="true",
            GITHUB_REF="refs/heads/main",
            GITHUB_SHA=head,
            GITHUB_REPOSITORY="zcm58/FPVS-Studio-2.0",
        )
        if case == "workflow-tag":
            env["GITHUB_REF"] = "refs/tags/v3.1.8"
        elif case == "workflow-fork":
            env["GITHUB_REPOSITORY"] = "example/FPVS-Studio-2.0"
        elif case == "workflow-other-sha":
            env["GITHUB_SHA"] = "0" * 40
    result = subprocess.run(
        [shell, "-NoProfile", "-NonInteractive", "-Command", GUARD],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=25,
    )
    if case in {"main", "main-workflow"}:
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip() == head
    else:
        assert result.returncode != 0
        assert head not in result.stdout


def test_bundle_and_release_artifact_provenance(tmp_path):
    source = "a" * 40
    version = "3.1.9"
    directory = tmp_path / "studio"
    directory.mkdir()
    exe = directory / "FPVS Studio.exe"
    exe.write_bytes(b"app")
    receipt = tmp_path / "bundle-source.json"
    manifest = tmp_path / "current-owned-files.txt"
    tool = [sys.executable, str(SCRIPTS / "installer_build_source.py")]
    subprocess.run([*tool, "record-bundle", receipt, source, version, directory], check=True)
    digest = hashlib.sha256(b"app").hexdigest()
    updater = hashlib.sha256(b"updater").hexdigest()
    contents = (
        f"FPVS-STUDIO-OWNED-FILES-1\r\nkind=current\r\nversion={version}\r\n"
        f"FPVS Studio.exe|{digest}\r\nUpdater/FPVS Studio Updater.exe|{updater}\r\n"
    )
    manifest.write_bytes(contents.encode("utf-8-sig"))
    verify = [*tool, "verify-bundle", receipt, source, version, manifest]
    subprocess.run(verify, check=True)
    assert subprocess.run([*tool, "verify-bundle", receipt, "b" * 40, version, manifest]).returncode
    manifest.write_bytes(contents.replace(digest, updater).encode("utf-8-sig"))
    assert subprocess.run(verify).returncode
    manifest.write_bytes(contents.encode("utf-8-sig"))
    audit = tmp_path / "dll-origin-audit.json"
    audit.write_text(
        json.dumps(
            {
                "assets": {
                    f"FPVS-Studio-Setup-{version}.exe": {"sha256": "c" * 64},
                    f"FPVS-Studio-Update-{version}.json": {"sha256": "d" * 64},
                }
            }
        )
    )
    final = tmp_path / "installer-source.json"
    subprocess.run([*tool, "record-installer", final, source, version, manifest, audit], check=True)
    assert json.loads(final.read_text()) == {
        "schema_version": 1,
        "repository": "zcm58/FPVS-Studio-2.0",
        "source_commit": source,
        "version": version,
        "setup_sha256": "c" * 64,
        "update_sha256": "d" * 64,
        "target_inventory_sha256": hashlib.sha256(manifest.read_bytes()).hexdigest(),
    }


@pytest.mark.parametrize(
    "case", ["preview", "main", "feature", "detached", "dirty", "moved", "workflow"],
)
def test_preview_requires_clean_local_integration(tmp_path, main_checkout, case):
    shell = shutil.which("powershell.exe") or shutil.which("pwsh")
    if not shell:
        pytest.skip("The installer guard requires PowerShell")
    git = main_checkout
    head = git("rev-parse", "HEAD")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GITHUB_")}
    if case != "main":
        git("checkout", "-b", "feature" if case == "feature" else "codex/studio-4-integration")
    if case == "dirty":
        (tmp_path / "extra.py").write_text("pass\n")
    elif case == "moved":
        head = "f" * 40
    elif case == "detached":
        git("checkout", "--detach", head)
    elif case == "workflow":
        env["GITHUB_ACTIONS"] = "true"
    result = subprocess.run(
        [shell, "-NoProfile", "-NonInteractive", "-File", "scripts/assert_installer_preview.ps1",
         "-ExpectedSourceCommit", head],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=25,
    )
    if case == "preview":
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip() == head
    else:
        assert result.returncode != 0
        assert head not in result.stdout


def test_preview_stage_rejects_release_options_before_writing():
    shell = shutil.which("powershell.exe") or shutil.which("pwsh")
    if not shell:
        pytest.skip("The installer guard requires PowerShell")
    for extra in (
        ["-SkipSmoke"], ["-BuildLabel", "release"], ["-BaselineInventory", "previous.json"],
    ):
        result = subprocess.run(
            [shell, "-NoProfile", "-NonInteractive", "-File", str(SCRIPTS / "build_installer.ps1"),
             "-PreRelease", "-AllowVisibleGui", *extra],
            capture_output=True, text=True, timeout=20,
        )
        assert result.returncode != 0
        assert "without a custom label" in result.stderr
