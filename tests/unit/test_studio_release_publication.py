"""Exercise the guarded stable installer entry points with local synthetic GitHub replies."""

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "publication", ROOT / "scripts/publish_studio_release.py"
)
assert spec is not None and spec.loader is not None
publication = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publication)
SHA = "a" * 40
TAG = "v1.2.3"


@pytest.fixture
def candidate():
    local = {"installer.exe": {"size_bytes": 9, "sha256": "f" * 64}}
    row = {"id": 25, "name": "installer.exe", "size": 9, "digest": "sha256:" + "f" * 64}
    release = {
        "id": 7,
        "tag_name": TAG,
        "draft": True,
        "immutable": False,
        "prerelease": False,
        "assets": [dict(row, state="uploaded")],
    }
    source = {"version": TAG[1:], "source_commit": SHA, "target_inventory_sha256": "a" * 64}
    acceptance = {
        "target_release_id": 7,
        "target_version": TAG[1:],
        "source_commit": SHA,
        "target_inventory_sha256": "a" * 64,
        "target_assets": [row],
    }
    return local, release, source, acceptance


def test_local_provenance_binds_inventory_and_exact_assets(tmp_path, monkeypatch):
    inventory = tmp_path / "build/label/installer-inventory"
    installers = tmp_path / "dist/label/installer"
    inventory.mkdir(parents=True)
    installers.mkdir(parents=True)
    setup = "FPVS-Studio-Setup-1.2.3.exe"
    update = "FPVS-Studio-Update-1.2.3.json"
    (installers / update).write_text(json.dumps({"target_version": "1.2.3", "patches": []}))
    (inventory / "current-owned-files.txt").write_bytes(b"inventory")
    assets = {
        name: {"sha256": "a" * 64}
        for name in (setup, update, setup + ".sha256", update + ".sha256")
    }
    source = {
        "schema_version": 1,
        "repository": publication.REPOSITORY,
        "source_commit": SHA,
        "version": "1.2.3",
        "setup_sha256": "a" * 64,
        "update_sha256": "a" * 64,
        "target_inventory_sha256": hashlib.sha256(b"inventory").hexdigest(),
    }
    (inventory / "dll-origin-audit.json").write_text(json.dumps({"assets": assets}))
    (inventory / "installer-source.json").write_text(json.dumps(source))
    commands = []
    monkeypatch.setattr(publication, "ROOT", tmp_path)
    monkeypatch.setattr(publication, "command", lambda *args: commands.append(args))
    assert publication.local_build("label", SHA) == (source, installers, assets)
    assert any("check_release_dll_origins.ps1" in arg for arg in commands[0])
    with pytest.raises(ValueError, match="canonical main"):
        publication.local_build("label", "b" * 40)
    (inventory / "current-owned-files.txt").write_bytes(b"changed")
    with pytest.raises(ValueError, match="digests"):
        publication.local_build("label", SHA)


@pytest.mark.parametrize("wrong_ref", ["main", "tag"])
def test_sources_must_match_main_and_the_annotated_tag(monkeypatch, wrong_ref):
    main = "b" * 40 if wrong_ref == "main" else SHA
    tag = "b" * 40 if wrong_ref == "tag" else SHA
    refs = f"{main}\trefs/heads/main\n{tag}\trefs/tags/{TAG}^{{}}"
    monkeypatch.setattr(publication, "command", lambda *args: refs)
    with pytest.raises(ValueError, match="annotated"):
        publication.check_refs(TAG, SHA)


def test_stage_resumes_only_missing_assets_and_rejects_mismatches(candidate, tmp_path, monkeypatch):
    assets, release, _, _ = candidate
    notes = tmp_path / "notes.md"
    notes.write_text("Release notes.")
    monkeypatch.setattr(publication, "find_release", lambda tag: dict(release, assets=[]))
    monkeypatch.setattr(publication, "api", lambda endpoint: release)
    calls = []
    monkeypatch.setattr(publication, "command", lambda *args: calls.append(args))
    publication.stage(TAG, SHA, tmp_path, assets, notes)
    assert len(calls) == 1
    assert calls[0][:3] == ("gh", "release", "upload")
    assert "--clobber" not in calls[0]
    calls.clear()
    monkeypatch.setattr(publication, "find_release", lambda tag: release)
    publication.stage(TAG, SHA, tmp_path, assets, notes)
    assert not calls
    release["assets"][0]["digest"] = "sha256:" + "b" * 64
    with pytest.raises(ValueError, match="mismatched"):
        publication.stage(TAG, SHA, tmp_path, assets, notes)
    assert not calls


@pytest.mark.parametrize(
    "changes",
    [
        {"head_branch": "experimental/python-3.11"},
        {"head_sha": "b" * 40},
        {"event": "pull_request"},
        {"conclusion": "failure"},
        {"path": "other.yml"},
    ],
)
def test_wrong_hosted_run_cannot_supply_evidence(monkeypatch, changes):
    run = {
        "id": 42,
        "repository": {"full_name": publication.REPOSITORY},
        "path": publication.WORKFLOW,
        "event": "workflow_dispatch",
        "head_branch": "main",
        "head_sha": SHA,
        "status": "completed",
        "conclusion": "success",
        **changes,
    }
    monkeypatch.setattr(publication, "api", lambda endpoint: run)
    with pytest.raises(ValueError, match="successful main"):
        publication.acceptance(42, SHA)


def test_new_staging_creates_only_a_draft_before_upload(candidate, tmp_path, monkeypatch):
    assets, release, _, _ = candidate
    notes = tmp_path / "notes.md"
    notes.write_text("Sample release notes.")
    replies = iter((None, dict(release, assets=[])))
    monkeypatch.setattr(publication, "find_release", lambda tag: next(replies))
    monkeypatch.setattr(publication, "api", lambda endpoint: release)
    calls = []
    monkeypatch.setattr(publication, "command", lambda *args: calls.append(args))
    publication.stage(TAG, SHA, tmp_path, assets, notes)
    create, upload = calls
    assert create[:4] == ("gh", "release", "create", TAG)
    assert "--draft" in create and "--verify-tag" in create
    assert create[create.index("--target") + 1] == SHA
    assert upload[:3] == ("gh", "release", "upload")


def test_acceptance_downloads_only_the_successful_current_attempt(monkeypatch):
    run = {
        "id": 42,
        "repository": {"full_name": publication.REPOSITORY},
        "path": publication.WORKFLOW,
        "event": "workflow_dispatch",
        "head_branch": "main",
        "head_sha": SHA,
        "status": "completed",
        "conclusion": "success",
        "run_attempt": 2,
    }
    monkeypatch.setattr(publication, "api", lambda endpoint: run)

    def download(*args):
        assert args[:4] == ("gh", "run", "download", "42")
        assert args[args.index("--name") + 1] == "studio-publication-receipt-2"
        (Path(args[-1]) / "release-assets.json").write_text('{"target_release_id":7}')
        return ""

    monkeypatch.setattr(publication, "command", download)
    assert publication.acceptance(42, SHA) == {"target_release_id": 7}


def test_disabled_immutability_stops_publication(candidate, tmp_path, monkeypatch):
    assets, release, source, receipt = candidate
    monkeypatch.setattr(publication, "acceptance", lambda run_id, sha: receipt)
    monkeypatch.setattr(publication, "check_refs", lambda tag, sha: None)
    monkeypatch.setattr(
        publication,
        "api",
        lambda name: {"enabled": False} if name == "immutable-releases" else release,
    )
    monkeypatch.setattr(publication, "command", lambda *args: pytest.fail("unexpected write"))
    with pytest.raises(ValueError, match="immutable releases"):
        publication.publish(TAG, source, tmp_path, assets, 42)


def test_publish_verifies_the_accepted_assets_before_mutation_and_on_retry(
    candidate, tmp_path, monkeypatch
):
    assets, release, source, receipt = candidate
    monkeypatch.setattr(publication, "acceptance", lambda run_id, sha: receipt)
    monkeypatch.setattr(publication, "check_refs", lambda tag, sha: None)
    monkeypatch.setattr(
        publication,
        "api",
        lambda endpoint: {"enabled": True} if endpoint == "immutable-releases" else release,
    )
    calls = []

    def fake_command(*args):
        calls.append(args)
        if "PATCH" in args:
            release.update(draft=False, immutable=True)
        return ""

    monkeypatch.setattr(publication, "command", fake_command)
    release["assets"][0]["id"] += 1
    with pytest.raises(ValueError, match="replaced"):
        publication.publish(TAG, source, tmp_path, assets, 42)
    assert not calls
    release["assets"][0]["id"] -= 1
    for _ in range(2):
        publication.publish(TAG, source, tmp_path, assets, 42)
    assert sum("PATCH" in call for call in calls) == 1
    assert sum("verify-asset" in call for call in calls) == 2


def test_windows_acceptance_uses_main_environment_and_success_only_receipt():
    text = (ROOT / publication.WORKFLOW).read_text(encoding="utf-8")
    assert "environment: installer-release" in text
    assert "github.ref == 'refs/heads/main'" in text
    assert "$env:RELEASE_SOURCE -cne $env:GITHUB_SHA" in text
    publishing = text.split("- name: Retain the accepted asset identities for publication")[1]
    assert "studio-publication-receipt-${{ github.run_attempt }}" in publishing
    assert "always()" not in publishing
