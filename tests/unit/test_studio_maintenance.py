"""Regression checks for per-user, per-build Maintenance. No executable is launched."""

from __future__ import annotations

import hashlib
import os
from dataclasses import replace
from threading import Event
from types import SimpleNamespace

import pytest

from fpvs_studio.updates import maintenance as m
from fpvs_studio.updates.models import UpdateCancelled, UpdateError


@pytest.fixture
def registered(monkeypatch, tmp_path):
    root = tmp_path / "Programs" / "FPVS Studio Preview"
    root.mkdir(parents=True)
    uninstall = root / "unins000.exe"
    uninstall.write_bytes(b"inert uninstaller")
    setup = tmp_path / "Original Preview Installer.exe"
    setup.write_bytes(b"inert installer")
    target = m.runtime.InstalledApplication(root, m.__version__)
    registration = {
        "DisplayName": f"FPVS Studio Preview {target.version}",
        "InstallLocation": str(root),
        "UninstallString": f'"{uninstall}"',
        "EstimatedSize": 2048,
        "StudioUninstallSHA256": hashlib.sha256(uninstall.read_bytes()).hexdigest(),
        "StudioSetupPath": str(setup),
        "StudioSetupSHA256": hashlib.sha256(setup.read_bytes()).hexdigest(),
    }
    launches = []
    monkeypatch.setattr(m, "IS_PREVIEW", True)
    monkeypatch.setattr(m, "APP_NAME", "FPVS Studio Preview")
    monkeypatch.setattr(
        m,
        "sys",
        SimpleNamespace(
            platform="win32",
            frozen=True,
            executable=str(root / "FPVS Studio.exe"),
        ),
    )
    monkeypatch.setattr(m, "_details", lambda: registration)
    monkeypatch.setattr(m.runtime, "registered_installation", lambda: target)
    monkeypatch.setattr(m.runtime, "is_staged_helper", lambda: True)
    monkeypatch.setattr(m.runtime, "studio_is_running", lambda _: False)
    monkeypatch.setattr(
        m.runtime, "helper_cache_dir", lambda: tmp_path / "FPVS Studio Preview" / "updater-helper"
    )

    def launch(args, **kwargs):
        launches.append(args)
        return SimpleNamespace(wait=lambda: 0)

    monkeypatch.setattr(m, "launch_independent_process", launch)
    return target, registration, launches


@pytest.mark.parametrize("action", m.ACTIONS)
def test_open_from_studio_selects_only_a_review(registered, monkeypatch, action):
    target, _, launches = registered
    monkeypatch.setattr(m.runtime, "helper_command", lambda *args: list(args))
    monkeypatch.setattr(m.runtime, "spawn_helper_command", launches.append)
    m.open_review(action, Event())
    assert launches == [["--review", action]]
    m.sys.executable = str(target.root.parent / "FPVS Studio.exe")
    with pytest.raises(UpdateError):
        m.open_review(action, Event())
    assert len(launches) == 1


@pytest.mark.parametrize("action", m.ACTIONS)
def test_only_explicit_reset_requests_settings_deletion(registered, action):
    target, _, launches = registered
    info = m.inspect_installation()
    result = m.apply_local(info, action, info.setup, Event())
    assert result == ("repaired" if action == "repair" else "uninstall")
    assert len(launches) == 1
    path = info.setup if action == "repair" else target.root / "unins000.exe"
    assert launches[0][0] == str(path)
    assert ("/RESETSTUDIO=1" in launches[0]) == (action == "reset")
    assert ("/STUDIOMAINTENANCE=1" in launches[0]) == (action != "repair")
    assert ("/NOLAUNCH=1" in launches[0]) == (action == "repair")


@pytest.mark.parametrize(
    "change",
    [
        "moved",
        "arguments",
        "links",
        "changed",
        "missing",
        "production",
        "preview_path",
        "running",
        "started_late",
        "other_version",
        "source",
        "cancelled",
        "project",
        "stale",
        "no_stage",
        "invalid",
        "busy",
        "wrong_name",
        "repair_hash",
        "stale_registry",
    ],
)
def test_failed_checks_launch_nothing(registered, monkeypatch, tmp_path, change):
    target, reg, launches = registered
    info = m.inspect_installation()
    path = info.uninstaller
    assert path
    cancel = Event()
    action = "reset"
    if change == "moved":
        reg["UninstallString"] = str(tmp_path / path.name)
    elif change == "arguments":
        reg["UninstallString"] += " /unsafe"
    elif change == "links":
        try:
            os.link(path, tmp_path / "extra.exe")
        except OSError:
            pytest.skip("Cannot create a hardlink")
    elif change == "changed":
        path.write_bytes(b"another file")
    elif change == "missing":
        reg.pop("StudioUninstallSHA256")
    elif change == "production":
        monkeypatch.setattr(m, "IS_PREVIEW", False)
        action = "repair"
    elif change == "preview_path":
        monkeypatch.setattr(m.runtime, "helper_cache_dir", lambda: tmp_path / "other")
    elif change in ("running", "started_late"):
        states = iter([True] if change == "running" else [False, True])
        monkeypatch.setattr(m.runtime, "studio_is_running", lambda _: next(states))
    elif change == "other_version":
        monkeypatch.setattr(
            m.runtime, "registered_installation", lambda: replace(target, version="3.2.1")
        )
    elif change == "source":
        m.sys.frozen = False
    elif change == "cancelled":
        cancel.set()
    elif change == "project":
        (target.root / "project.json").write_text("synthetic")
    elif change == "stale":
        info = replace(info, size_kib=1024)
    elif change == "no_stage":
        monkeypatch.setattr(m.runtime, "is_staged_helper", lambda: False)
    elif change == "invalid":
        action = "unknown"
    elif change == "busy":
        from fpvs_studio.updates.cache_io import locked_cache

        with locked_cache(m.runtime.helper_cache_dir().parent / "updater-install"):
            with pytest.raises(UpdateError):
                m.apply_local(info, action, info.setup, cancel)
        assert not launches
        return
    elif change == "wrong_name":
        reg["DisplayName"] = "FPVS Studio 3.2.1"
    elif change == "repair_hash":
        assert info.setup
        info.setup.write_bytes(b"wrong preview")
        action = "repair"
    elif change == "stale_registry":
        reads = iter([info, replace(info, size_kib=1024)])
        monkeypatch.setattr(m, "inspect_installation", lambda: next(reads))
    with pytest.raises((UpdateError, UpdateCancelled)):
        m.apply_local(info, action, info.setup, cancel)
    assert not launches


def test_relocated_original_preview_installer(registered, tmp_path):
    _, _, launches = registered
    info = m.inspect_installation()
    selected = tmp_path / "moved setup.exe"
    assert info.setup
    selected.write_bytes(info.setup.read_bytes())
    m.apply_local(info, "repair", selected, Event())
    assert launches[0][0] == str(selected)


def test_failed_repair_is_not_success(registered, monkeypatch):
    info = m.inspect_installation()
    monkeypatch.setattr(
        m, "launch_independent_process", lambda *a, **kw: SimpleNamespace(wait=lambda: 7)
    )
    with pytest.raises(UpdateError, match="Repair did not complete"):
        m.apply_local(info, "repair", info.setup, Event())
