"""Keep the experimental Recording Companion out of Studio's stable distribution."""

from pathlib import Path


def test_stable_studio_excludes_recording_companion():
    repo = Path(__file__).resolve().parents[2]
    package = repo / "src" / "fpvs_studio"
    experimental_paths = [
        repo / "companion",
        package / "assets" / "recording-companion.zip",
        package / "recording_companion.py",
        package / "companion_installer.py",
        package / "gui" / "companion_gate.py",
        package / "gui" / "recording_companion_dialog.py",
    ]
    assert [path.relative_to(repo) for path in experimental_paths if path.exists()] == []
