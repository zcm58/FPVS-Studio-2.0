# AGENTS.md

## Scope of this directory

`packaging/` contains developer build configuration for local Windows executable
artifacts. It is not application runtime code and must not own project data, user
settings, templates, or runtime/session contracts.

## Requirements

- Start packaging work from `docs/PACKAGING.md`, `ARCHITECTURE.md`, and
  `pyproject.toml`.
- Keep `scripts/build_exe.ps1` as the developer entry point for local executable builds.
- Keep `scripts/build_installer.ps1` as the developer entry point for local Inno Setup
  installer builds. Require the [canonical main check](../scripts/assert_installer_main.ps1)
  before compiling a production installer. Bind the existing executable bundle and
  final release assets to the same clean source. Development executable builds and
  isolated inert installer fixtures have separate entry points.
- Keep `scripts/build_release.ps1` and `scripts/build_release.cmd` as thin convenience
  wrappers over the executable and installer scripts; do not duplicate stage logic there.
- Generate direct patch payloads with `scripts/build_patch.py` from authenticated
  baseline inventories and the complete target bundle. Use the shared Inno script's
  patch mode; preserve the complete target ownership manifest and full installer.
- Keep build outputs under ignored `build/` and `dist/` paths.
- Keep the restricted PyInstaller process PATH and audit both native origin
  tables before installer compilation. Run the
  [pre-upload check](../docs/PACKAGING.md#direct-patch-releases) on the exact
  build label selected for release.
- Keep packaging dependencies in the `packaging` optional dependency group.
- Keep app-version changes centralized in `pyproject.toml`; `src/fpvs_studio/__init__.py`
  must read `__version__` from source-tree `pyproject.toml` when present and fall back
  to installed package metadata for bundled installs, and `tests/unit/test_package_metadata.py`
  guards this.
- If replacing branding, update the canonical high-resolution PNG at
  `packaging/assets/fpvs-studio-icon-1024.png`, run
  `scripts/sync_branding_assets.ps1`, and keep PyInstaller, Inno Setup, and GUI
  application-window icon loading pointed at the generated packaged icon.

## Restrictions

- When changing installer presentation or branding, preserve native Windows control
  conventions, concise action labels and a clear next step. Check text and asset
  legibility at relevant scaling in an explicitly authorized installer smoke session;
  documentation or asset edits alone do not authorize running an installer.
- Do not write installer/build logic that deletes or rewrites QSettings, project roots,
  `.fpvs-studio/templates/`, `runs/`, or `logs/`.
- Do not vendor PyInstaller or third-party wheels into the repository.
- Do not vendor Inno Setup binaries into the repository.
- Do not turn packaging scripts into GitHub release automation without updating
  `docs/PACKAGING.md` and the architecture task recipe.

## Verification

- Run `./scripts/verify.ps1 -Scope packaging -Tier focused` before a
  release build. Build or installer execution remains an explicit packaging task.
