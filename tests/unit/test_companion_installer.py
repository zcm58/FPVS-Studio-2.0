from zipfile import BadZipFile, ZipFile

import pytest

from fpvs_studio import companion_installer as installer


def test_shipped_installer_exports_intact(tmp_path):
    destination = tmp_path / installer.INSTALLER_NAME
    destination.write_bytes(b"old")
    installer.save_installer(destination)
    exported = destination.read_bytes()
    assert exported.startswith(b"MZ")
    with ZipFile(installer.PAYLOAD) as bundle:
        assert bundle.namelist() == [installer.INSTALLER_NAME]
        assert exported == bundle.read(installer.INSTALLER_NAME)


def test_broken_payload_preserves_existing_export(tmp_path, monkeypatch):
    bundle = tmp_path / "broken.zip"
    bundle.write_bytes(b"incomplete")
    destination = tmp_path / installer.INSTALLER_NAME
    destination.write_bytes(b"previous")
    monkeypatch.setattr(installer, "PAYLOAD", bundle)
    with pytest.raises(BadZipFile):
        installer.save_installer(destination)
    assert destination.read_bytes() == b"previous"
    assert set(tmp_path.iterdir()) == {bundle, destination}


def test_interrupted_usb_write_preserves_existing_installer(tmp_path, monkeypatch):
    destination = tmp_path / installer.INSTALLER_NAME
    destination.write_bytes(b"previous")

    def interrupted(source, output):
        output.write(source.read(20))
        raise OSError("Drive full")

    monkeypatch.setattr(installer, "copyfileobj", interrupted)
    with pytest.raises(OSError, match="Drive full"):
        installer.save_installer(destination)
    assert destination.read_bytes() == b"previous"
    assert list(tmp_path.iterdir()) == [destination]
