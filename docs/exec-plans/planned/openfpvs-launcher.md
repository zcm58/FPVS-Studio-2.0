# OpenFPVS Launcher

Status: Planned

Priority: Low. Deferred with no target release. Studio 4.0 and Toolbox can ship independently.

Date: 2026-12-18

## Researcher workflow

A lab downloads a lightweight Windows launcher built in C# with .NET. From one
window, the researcher can install Studio on an acquisition PC, Toolbox on an
analysis PC, or both on a shared workstation. Each app shows its installed
version and offers Install or Launch. Existing installations are recognized.

Keep standalone installers and direct shortcuts. Once installed, either app
must start offline without an account, even if the launcher is closed, removed
or broken. The launcher can exit immediately after opening an app.

## First implementation when prioritized

1. Inventory the installation records, signed release assets and update tools
   for both apps. Document how to identify an existing installation, its
   channel and its executable. Keep Preview and production separate.
2. Prototype a small C# desktop window. Choose the UI framework and .NET
   deployment model after measuring download size, cold start and idle memory
   on a clean Windows machine without a developer toolchain. Prioritize use
   by standard Windows accounts on managed lab PCs.
3. Add installation and launch for each app. Show download progress, allow
   cancellation, verify the package before running it and confirm the installed
   version afterward. If one installation fails, leave the working app usable
   and offer retry for the failed one.
4. Keep each app's runtime, installer and maintenance utility independent.
   Reuse the existing [Studio maintenance flow](../../PACKAGING.md#windows-maintenance).
   Avoid automatic updates during acquisition. Keep the launcher out of
   stimulus playback, recording, analysis and study storage.

## Compatibility and acceptance

Use [handoff format and workflow support](../../PROJECT_CONFIG.md#versioning-and-maintenance)
to evaluate a Studio and Toolbox pair. Matching release numbers alone do not
establish compatibility. Record which installed versions passed a representative
export and import. Distinguish an untested pair from a known incompatibility.

- Test Studio only, Toolbox only, both together and both already installed.
- Exercise offline launch, a canceled download, a rejected package, a failed
  second install and retry under a standard user account.
- Close and remove the launcher on a disposable machine. Confirm both apps
  still open directly and synthetic studies, results and preferences survive.

## Later options

Consider coordinated update recommendations, version pinning, rollback,
Recording Companion and macOS support after the install and launch workflow
has been evaluated. Decide repository ownership and release numbering when
the project becomes active.
