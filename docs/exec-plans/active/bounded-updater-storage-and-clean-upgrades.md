# Bounded Updater Storage And Clean Upgrades

Status: Active

## Studio update reminders (2026-12-21)

- Share reliable session shutdown and coarse crash activity across stable 3.x
  and Studio 4.0. Keep installer verification and the Preview channel isolated.
- Add background retries and daily discovery, per-release deferral, Welcome and
  Help actions and last-check details under Diagnostics. Keep checks and prompts
  away from participant work. Leave installation and any project save explicit.
- Verify both versions with isolated settings, simulated failures, delayed
  callbacks, clock changes, startup, manual checks, busy states and shutdown.
  Check installed-channel and source UI at minimum/default sizes in both
  themes. Run focused and repository-wide checks before pushing.

The Windows checks used local test profiles, simulated releases and a virtual
clock for the long intervals. Failure backoff was 5 minutes, 30 minutes, then
2 hours. A successful check restored daily discovery. The tests covered
deferral through a participant launch, a late result, manual supersession,
dismissal, restart, expiry, a new version, disabled updates and shutdown.
The Preview build keeps stable discovery and installation disabled.

On Python 3.10, Studio 3.2.2 passed 6,975 precommit tests with 42 skips
and 351 visible Qt tests. On Python 3.11, Studio 4.0.0 passed 7,696
precommit tests with 43 skips, 24 subtests and 363 visible Qt tests.
The focused updater suite passed 377 tests on each version. Windows
link permissions and platform requirements account for skips. At 100%
scaling, Welcome fit 760×520 and 1120×720, and Diagnostics fit 860×560 and
1000×680, each in light and dark. The checks exercised the source UI and
simulated packaged behavior. No installer or production update was run.

During repeated test sessions, a deleted Welcome button received a late
result. The controller now checks Qt object validity. Deferred job doubles
only replace workers they own. An early 4.0 test run hit a native fault
during collection while a release worker was active. A 3.x test runner
stalled in window deletion while a project worker was reading settings.
GUI fixtures now isolate release lookups and drain short-lived work before
dispatching deferred window deletions. Both suites passed on rerun. Neither
symptom establishes the cause of a reported field shutdown.

## Current baseline (Studio 3.1.0)

Bounded cache handling, digest verification, download locking, and installer
owned-file reconciliation are in the shipped updater and setup. Studio and
Update & Repair use **Download and Install**. The 3.1.0 release recorded 246
visible Qt tests, packaged Studio and standalone updater smoke checks, and a
metadata check from the extracted 3.0.1 updater against the published release.
The disposable Windows release job verified fresh install, direct 3.0.1 →
3.1.0 upgrade, installed launch and uninstall. Both installs matched all 7,995
owned files. The upgrade removed obsolete package metadata and preserved
settings, project and unrelated-file sentinels.
[Studio 3.1.0 verification](../completed/release-3.1.0.md).

## Remaining native Windows acceptance

1. In a disposable Windows snapshot, qualify an installed updater-driven upgrade
   through **Download and Install**, from verified selection through Save,
   helper commitment, Studio exit and relaunch. Exercise Save cancellation and
   retry from the verified cache, uncommitted close/shutdown, and the supported
   asset path. Record the installed version and owned-file parity for each path.
2. Exercise historical chained and skipped-version upgrades using published
   baselines supported by the current inventory. Verify known obsolete-file and
   journal cleanup while preserving modified or unrelated content, project data
   and preferences.
3. Complete native recovery and cache cases in the
   [lifecycle checklist](../../../packaging/inno/LIFECYCLE_TESTS.md), including
   locked files, interrupted replacement or journal writes, unsafe paths,
   same-size corruption, concurrent download and uninstall with an active lock.
   Record recovery or safe failure and verify the next clean retry.

Close when the retained evidence covers the remaining cases or names an explicit,
approved deferral. Use the existing updater, GUI, and packaging tests for any
source changes found necessary by those checks.

## Unattended verification (November 19, 2026)

The 41 selected visible Windows Qt cases passed. Controlled callbacks covered
download-to-install handoff, cancellation and retry, close and Save
interruption, standalone repair, and recovery after failure. The retained
3.1.0 updater executable passed its built-in visible smoke and reported
standalone repair and repair after a synthetic failure. The smoke used neither
network nor an installer.

The updater source run recorded 383 passes, four Windows symlink-privilege
skips, and one elapsed-time failure. Its real-child cancellation test received
the expected cancellation, but took 6.64 seconds against the five-second
assertion. The packaging run recorded 214 passes and a 15-second timeout
during the PyInstaller PATH save/restore subprocess. Both timings repeated in
a narrower selection during concurrent Windows verification. The helper test
started its clock before spawning Python. It now measures from the request to
cancel and retains its five-second limit. That test and both immediate cleanup
cases passed after the change. The packaging subprocess still reached 15 seconds.
An isolated diagnostic with a longer subprocess allowance completed all of the
same PATH assertions in about 15 seconds. The final branch-wide run passed
the packaging test at its original 15-second subprocess limit.
Disposable managed upgrades, historical upgrades, and native recovery and
cache cases remain open.

## Combined download and install follow-up (October 30, 2026)

The updater uses one explicit **Download and Install** action. That click authorizes
the verified download and ensuing installation, without a second Install and Restart
button or redundant install-confirmation prompt. The successful download job must
finish and clean up its worker before the action continues directly to the existing
Save callback and helper handoff. Save is called once; canceling it stops the chain
and retains the verified cached installer for retry through the same button.
Closing/disposal, shutdown, cancellation or failure prevents continuation.

Standalone Update & Repair retains its separate repair check and uses the same
combined action for the selected installer. Helper nonce acceptance, GitHub digest
verification, cache and install locks, process identity and restart ownership remain
unchanged. Studio exits only after installation commitment and local job completion.
No version bump, build or release is part of this follow-up.

Coverage uses `tests/unit/test_update_dialog_jobs.py` with fake jobs/callbacks and
registered updater layout coverage. The visible manual path uses a fake installer
only, at the unchanged `680x600` / `760x620` in-app sizes and `680x660` / `760x680`
standalone sizes, and checks successful chaining, Save cancellation/cached retry,
close/shutdown cancellation and commitment before quit. Safe source verification
and actual installed patch/full upgrade acceptance are separate; real installation
has not been performed for this follow-up. See the current contracts in
[Packaging](../../PACKAGING.md#in-app-update-flow) and
[GUI workflow](../../GUI_WORKFLOW.md#gui-test-guidance).

Verification: the 16 new non-Qt orchestration regressions pass. GUI focused passes
114 tests and docs focused passes ten; Ruff/compilation, mypy over 260 source files,
the 14-scope config audit, repository garbage-collection checks and 65 harness,
import-boundary, registry and verification-driver tests pass. Updates focused reports
350 passed, seven failed and four skipped. The same seven hardlink/junction fixture
permission failures occurred before the change (334 passed before adding coverage).
Repo precommit was attempted and stops on six pre-existing E501 findings in the
untracked `.codex-tmp/cognitive-load-library-2026-10-29/prepare.py` and
`src/fpvs_studio/engines/standalone_contrast_example.py`; neither was edited.
Registered Qt, packaged GUI and installed-upgrade acceptance remain unrun.

Changed implementation owners are `gui/update_dialog.py`, `gui/updater_window.py`,
the updater button report in `gui/packaged_smoke.py`, and the stale full-installer
action name in `updates/helper_runtime.py`. Coverage lives in
`tests/gui/test_update_dialog.py` and `tests/unit/test_update_dialog_jobs.py`, routed
by `.agents/verification.toml`. Current contracts are updated in this plan, Packaging,
GUI workflow, architecture, the agent index and the updates package guidance.

## Release-note preview follow-up (October 28, 2026)

The updater preserves release-note bullet line breaks instead of joining all words
into one paragraph. Whitespace is normalized within each nonempty line; previews
retain at most four lines and 240 characters, with individual line elision and an
ellipsis for omitted lines. The full supplied summary remains available in the
tooltip and accessible description, and the GitHub release-page action is unchanged.
Release, download, verification, installation and shutdown behavior are unchanged.

Non-Qt regressions execute the real formatting method with a fake label; registered
Qt coverage checks short bullets and long/many-line notes at `680x600` / `760x620`,
both palettes and existing busy/error states. Safe verification passed: 52 updater
unit cases, GUI focused (95), docs focused (10), changed-file Ruff/compilation and
mypy over 245 source files. Registered Qt and visible verification remain unrun.
The manual smoke path is in [GUI workflow](../../GUI_WORKFLOW.md#gui-test-guidance).
The fix is published in [Studio 2.5.3](../completed/release-2.5.3.md).

## Installed 2.4.7 handoff failure (October 26, 2026)

The installed 2.4.7 app reports a GitHub timeout while preparing the 2.4.8 updater,
followed by a misleading "canceled before installation" message. The complete cached
2.4.8 installer matches the live official asset's identity, size and SHA-256
(`b06a20817ca2cf65a52edd8b6aff33a65c23dfefb585d1bbbcdcf3ea47cd5ef8`).
Registration remains 2.4.7; no installer was launched during diagnosis.

A deterministic pipe regression reproduces the misleading cancellation: preparation
reports its real error, Studio closes input, and the helper's reader marks the shared
worker cancellation event during failure cleanup. Terminal control state now prevents
that late EOF/cancel from overwriting the failure, while genuine earlier EOF/cancel
still prevents handoff. The progress dialog also preserves concrete errors and repair
controls despite a late cancellation flag. Metadata timeouts receive up to three
attempts within the existing overall budget, with cancelable retry waits and unchanged
release identity/hash verification. No trust or malformed-response failure is retried.
Studio now also preserves the helper's recovery window after a strictly validated
terminal apply error, instead of treating that visible window as a stalled worker and
terminating it after the cleanup grace period. Invalid/unfinished workers retain forced
cleanup. Synthetic subprocess regressions cover both behaviors without Qt or setup.

Coverage is in `test_update_helper.py`, `test_update_check.py`, and the registered
`tests/gui/test_update_dialog.py` minimum/default-size timeout regression. Updates focused
passes with 333 tests and four symlink-permission skips; GUI focused passes with 17 safe
tests; docs focused passes with ten tests. Ruff, compilation, and mypy (237 source files)
pass. Repo precommit ran with 3,149 passes, 11 skips and four Windows bundle permission
failures outside the updater. Three exact failures pass unchanged on rerun; the developer
publisher's source-preservation test still reports bundle access denied. This is not an
all-green precommit run. Registered Qt coverage remains unrun.
After integrating the current remote master for commit/push, focused checks pass again:
333 updater tests (four permission skips), 48 safe GUI tests, and ten docs tests, plus
changed-file Ruff and compilation. The newer GUI route includes launch-lifecycle checks.

A metadata-only check through the actual installed frozen updater finds 2.4.8 in
2.422 seconds; no GUI or installer is launched by that diagnostic. Source fixes need
a later Studio/updater rebuild and packaged release; they cannot change the already
installed binaries. The verified full 2.4.8 installer provides a direct recovery path
for this installation. Its execution awaits the user's explicit confirmation.

## Installation percentage follow-up (October 9, 2026)

The managed updater's existing bar now shows actual Inno installation percentages for
patch and full setup. The shared native callback posts to the updater window without
blocking installation; existing acceptance, locks, verification and restart retain
ownership. The percentage stays at 99 until managed success is confirmed. Preparation
and older installers without reporting keep the animated state.

Changed owners: `packaging/inno/fpvs_studio.iss`,
`src/fpvs_studio/gui/updater_window.py`, `src/fpvs_studio/updates/installer.py`,
`src/fpvs_studio/updates/helper_runtime.py` and
`src/fpvs_studio/updates/helper_service.py`.
Focused coverage: `tests/unit/test_update_patch.py`, `tests/unit/test_update_helper.py`,
`tests/unit/test_package_metadata.py` (exact reviewed progress-window constant), and
registered `tests/gui/test_update_dialog.py`; canonical UI/installation contracts are
`docs/GUI_WORKFLOW.md` and `docs/PACKAGING.md`, routed from `ARCHITECTURE.md` and
`docs/agent/agent-index.md`.

Acceptance: focused checks pass for updates (311 tests, four Windows permission skips),
packaging (181), GUI (17 safe non-Qt tests) and docs (10). Repo precommit passes with
2,921 tests, 20 subtests and 11 Windows symlink-permission skips, plus Ruff, Python
compilation, mypy (234 source files) and repository/doc audits. The shared Inno script
compiles with a tiny synthetic bundle; its temporary fixture is removed automatically.
Registered Qt coverage at 480x140 and 560x160 is added but not run.
Visible smoke: in an approved Windows session, use a synthetic
apply job to post 0, 37, 99 and 100 percent; confirm the percentage fits at both sizes,
100 is withheld until success, late progress cannot overwrite completion, and failure
still exposes complete error details and repair. Installed patch/full acceptance and
release artifact rebuild remain separate, unperformed checks.

## Native worker teardown follow-up (October 8, 2026)

The [Studio crash reliability work](../completed/studio-crash-reliability.md) also hardens updater,
Library and reporting job teardown. App-owned native threads and worker wrappers now
remain retained through native cleanup, with joins performed outside the GUI thread.
This preserves cancellation, installer handoff and trust/storage rules. Installed
release acceptance in this plan remains separate from source-level synthetic tests.

## Independent updater implementation (2026-09-14)

The [separate updater implementation](../completed/independent-updater.md) is complete
and owns the current check/download/handoff workflow. It retains this plan's bounded
cache and native installer protections while moving full baseline checks to Inno at
installation time. The latency investigation below records the preceding implementation;
its Python verifier remains available but is no longer used for normal candidate checks
or downloads. Outstanding installed/clean-PC release acceptance remains separate.

## Packaged Patch Verification Latency (2026-09-14)

- The user confirms v1.6.0 eventually finds the v1.6.1 patch after about two minutes,
  and reports a similar delay before downloading. Nonblocking stack samples from the
  running packaged process show startup/manual checks hashing baseline files, repeatedly
  loading ctypes kernel32 bindings through PyInstaller filesystem probes. A later sample
  during download shows the same path while closing directory handles.
- Reuse the Windows API bindings; retain fresh file handles, identity checks, and hashes.
  Keep only the current directory's ancestor pins across successive file reads, releasing
  them on parent changes, cancellation, or completion. This bounds open handles by path
  depth and preserves validation before each read; it never caches eligibility results.
- Report discovered release details before hashing completes. Worker phase events distinguish
  patch lookup, installed-file verification, cache reuse, and actual download. Actions stay
  disabled until the final verified result; existing save/install/restart behavior remains.
- Add loader-construction, fresh-read, cancellation, phase-order, and registered minimum/default
  dialog coverage. Measure the complete published bundle using the actual PyInstaller ctypes
  hook. Existing released binaries remain unchanged; a later build is needed for these changes.
- Manual checks now cancel a pending/running silent startup scan, whose worker drains
  normally without opening a duplicate prompt. Cache housekeeping is independent.
- A read-only comparison of all 7,058 published 1.6.1 bundle files, running under source
  Python with the actual PyInstaller ctypes hook enabled, took 148.422 seconds with
  the published reader and 47.625 seconds with reusable bindings/scoped directory pins.
  Both runs checked every file hash. This measures the reader change, not an installed
  end-to-end update or network download. Evidence: ignored
  `build/updater-performance/full-baseline-benchmark.json`.
- Updates focused: 241 passed, four Windows symlink-permission skips. GUI source checks
  pass; registered phase/geometry and startup-cancellation tests are added but not run.
  Final repo precommit passes with 1,455 tests and seven symlink-permission skips,
  plus Ruff, compilation, mypy, and repository/documentation audits.
  Visible acceptance: open Help > Check for Updates at 680x600 and 760x620, confirm the
  latest version appears during verification with actions disabled, then check the
  installed-file and transfer statuses during Download Update. No installer is launched.

## Patch Eligibility Investigation (2026-09-14)

- The user reports that the installed 1.5.3 updater selects the full 1.6.0 installer
  with the unregistered/unsupported reason, including after restarting the app.
  Read-only checks confirm the visible updater belongs to the installed executable,
  its published binary hash matches, the per-user registration is correct, and all
  installed baseline files match the authenticated 1.5.3-to-1.6.0 patch inventory.
- Separate frozen diagnostics, including a worker-thread probe after GUI imports,
  pass the original eligibility guard. The exact failing condition inside the user's
  original running updater has not been reproduced; do not claim a proven root cause.
- Source now obtains executable identity and effective x64 architecture from Windows
  APIs instead of mutable Python hints. Exact registration and full baseline hashing
  remain mandatory. Logs distinguish API, executable, registration, and version failures.
  Regression coverage checks native/emulated architecture, failed/truncated API results,
  source-process exclusion, and registration mismatches.
- Updater focused verification passes (238 tests, four Windows symlink-permission
  skips); repo precommit passes (1,452 tests, seven symlink-permission skips), including
  Ruff, compilation, mypy, and repository/documentation audits.
  Existing download/install/restart behavior is shared by patches and full
  installers. The original installed 1.5.3 executable and published 1.6.0 release are
  unchanged; source changes cannot be loaded by its Check Again button. A rebuilt
  candidate and installed end-to-end acceptance remain necessary before claiming this
  user's failure resolved.

## Installed Updater Repair (2026-09-11)

- The user reported the packaged updater showing `Current version: None` and
  `expected string or bytes-like object`; source execution worked. The installed
  copy still has complete 1.4.0 metadata alongside an empty historical
  `fpvs_studio-1.3.0.dist-info/licenses` directory. Read-only reproduction with the
  legacy metadata lookup returned `None` and raised the exact reported TypeError.
- With the app closed, verified the historical directory contained only the empty
  `licenses` directory and that the repair paths contained no reparse points.
  Reversibly renamed `_internal/fpvs_studio-1.3.0.dist-info` to
  `fpvs_studio-1.3.0.dist-info.disabled` in the user's installation. No files were
  deleted or application binaries changed. The legacy lookup now returns `1.4.0`.
- The current backend, using that installed version, successfully checked live
  GitHub metadata and selected `FPVS-Studio-Setup-1.5.2.exe`. Updater focused checks
  passed (226 tests, four Windows symlink-permission skips); packaging focused
  checks passed (168 tests), including the existing frozen-version regression.
  The source resolver already contains the 1.4.1 correction; no source fix was needed.
- Reopening the packaged app and using Help > Check for Updates remains the visible
  confirmation step. No Qt app, installer, or uninstaller was executed. This repair
  does not complete the outstanding installer lifecycle acceptance checks.

## Installed Version Regression (2026-09-05)

- The user installed the 1.4.0 candidate and reported `FPVS Studio version None`.
  Read-only inspection confirmed an empty retained `fpvs_studio-1.3.0.dist-info`
  directory preceding complete 1.4.0 metadata. Python's first-match version lookup
  returned `None` for that old directory.
- The 1.4.1 correction resolves frozen versions from exactly one complete FPVS Studio
  distribution under the bundle root and makes the packaging diagnostic ignore empty
  historical metadata directories. It does not delete installed files or directories.
- Regression coverage recreates the upgrade residue in temporary folders without Qt
  execution. The corrected installer still needs manual acceptance.
- Packaging focused verification passed (152 tests), and repo precommit passed
  (966 tests, five Windows symlink-permission skips), including Ruff, compilation,
  mypy, and repo/doc audits. The corrected resolver also read the existing installed
  metadata as 1.4.0 without modifying the installation or launching Qt.

## Merge Decision (2026-09-05)

- The user authorized merging the updater branch into `master`, superseding the
  earlier feature-branch hold below. The local merge is complete; pushing is deferred.
- Fresh updater focused verification passed (166 tests, four Windows symlink skips),
  and repo precommit passed (923 tests, five Windows symlink skips), including mypy
  and repository/documentation audits.
- Keep this plan active for the unperformed installer lifecycle acceptance checks.
  Merge authorization does not mark those checks as passed.

## Approved Decisions (2026-08-30)

- Work on `codex/bounded-updater-storage-clean-upgrades`.
- Canceled and interrupted downloads are discarded; retries start from zero. Under
  the exclusive cache lock, remove recognized abandoned partials regardless of age.
  This replaces the original 24-hour grace period, which conflicted with the strict
  payload-count bound and provided no benefit without download resumption.
- Verify installers using the selected GitHub release asset's SHA-256 metadata;
  missing or invalid digests disable in-app download/launch without a size-only fallback.
- Support published GitHub releases, including accumulated upgrade histories. There
  are no private or custom builds to support. Establish legacy ownership from exact
  authenticated published artifacts, never from arbitrary files in an existing install.
- Preserve projects, settings, templates, runs, logs, and unrecognized files. Update
  cache maintenance is independent of the user's configured FPVS Studio Root Folder.
- No disposable Windows VM or separate test account is available. The initial scope
  allowed safe local verification only, with no agent-run installation or Qt execution.
  The 2026-08-31 user acceptance and manual beta test below supplement this decision;
  unperformed lifecycle checks must not be reported as passed.

## User Acceptance And Beta Test (2026-08-31)

- The user reports that the GUI looks fine and accepts the expected updater layout
  changes. Record this as manual GUI acceptance, not as an executed automated Qt suite.
- Build a local `1.3.1b1` candidate (v1.3.1 beta 1) on the current feature branch. Keep
  the package version, bundled metadata, and setup filename aligned. Use isolated
  `build/beta-1.3.1b1/` and `dist/beta-1.3.1b1/` paths to preserve existing artifacts.
- The user will manually run the installer on this machine. The agent may build and
  inspect the artifact, but must not launch the app, installer, or uninstaller, run
  destructive failure/recovery tests, create a VM/account, or publish a GitHub release.
- Installer/upgrade/uninstall outcomes remain pending until actually reported or
  verified. The packaged-app launch check is deferred to the user's manual test; safe
  source checks, static bundle checks, and native installer compilation do not replace it.

## Summary

Harden the end-user updater so repeated downloads and in-place upgrades cannot grow
disk usage without a bound. Cache retention is the mandatory first milestone; later
milestones cover interrupted/concurrent downloads, obsolete installed files, installer
integrity, and regression coverage.

## Start Here

Read `src/fpvs_studio/updates/AGENTS.md`, `packaging/AGENTS.md`, and
`docs/PACKAGING.md`. The main owners are:

- cache/download: `src/fpvs_studio/updates/cache.py`, `cache_io.py`, and `downloader.py`
- shutdown/UI coordination: `src/fpvs_studio/gui/update_lifecycle.py`,
  `update_dialog.py`, and `controller.py`
- installed-file replacement: `packaging/inno/fpvs_studio.iss`, `owned_files.iss`, and
  `updater_cache.iss`; build inventories belong to `scripts/build_installer_inventory.py`
- focused coverage: `tests/unit/test_update_cache.py`, `test_update_download.py`,
  `test_installer_inventory.py`, and `tests/gui/test_update_dialog.py`

## Required Outcomes

1. **Bound the update cache.** On normal startup, inspect only the app-owned update
   cache. Delete completed installers at or below the running version, retain at most
   the highest valid newer installer, and delete recognized abandoned `.part` files
   under the exclusive lock. After successful housekeeping, the cache may contain at
   most one completed installer and one actively locked partial download. Delete only
   updater-recognized filenames,
   and make uninstall remove the app-owned update cache. Never clean projects,
   settings, templates, `runs/`, `logs/`, or files outside this exact cache.
   The payload bound excludes small lock/verification metadata. Cleanup failure is
   nonfatal at startup, but explicit downloads must not add payloads if required pruning
   cannot complete. Never delete an active writer's staging file.
2. **Make downloads interruption-safe.** Use one inter-process cache lock and a unique
   staging file per attempt. Cover open/read/stat/validation/replace in one cleanup
   lifecycle, and make application shutdown wait for or safely cancel updater work.
3. **Make upgraded app files match a fresh install.** An `N-1 -> N` upgrade must leave
   the same packaged application files as a fresh `N` install, excluding Inno
   uninstaller bookkeeping. Use an owned-file manifest or a staged replacement with
   rollback; do not blindly delete the whole install directory.
4. **Verify installers before reuse or launch.** Require a trusted SHA-256 digest for
   the selected release asset. A same-size file with different content must be rejected.
   Validate Authenticode too when release signing infrastructure exists, but creating
   that infrastructure is outside this plan.
5. **Lock the lifecycle down with tests.** Cover multiple cached versions, stale and
   active partials, every failure/finalization path, simultaneous attempts, shutdown,
   same-size corruption, post-update cleanup, and an obsolete installed-file sentinel.

## Original implementation sequence

1. Implement cache policy plus `tmp_path` unit tests before changing GUI or packaging.
2. Add download locking/final cleanup, then GUI shutdown coordination and registered
   Qt coverage.
3. Add digest verification and update the documented GitHub Release contract.
4. Add safe installed-file reconciliation and a Windows two-version packaging check.

## Progress

- [x] Review implementation and approve policy defaults.
- [x] Establish clean feature branch and updater/packaging baseline (25 tests).
- [x] Bounded cache, cancellation, cross-process locking, and digest verification.
- [x] Non-blocking GUI lifecycle and registered regression coverage.
- [x] Owned-file reconciliation for published legacy and future installations.
- [x] Safe local focused/precommit checks and documentation.
- [x] 3.1.0 packaged smoke and disposable fresh-install, direct 3.0.1 upgrade
  and ordinary uninstall.
- [ ] Managed updater, historical upgrade, native recovery and extended cache
  acceptance listed above.
- [x] User-reported visible GUI acceptance (2026-08-31); automated Qt suite not run.
- [x] Build and hand off the local `1.3.1b1` manual-test installer.
- [x] Fix the beta 1 profile lookup failure and hand off `1.3.1b2` for a manual retry.
- [x] Final implementation review and safe verification for feature-branch handoff
  (2026-09-02).

## Repository Wrap-Up (2026-09-02)

- Independent read-only reviews of the updater backend and native installer found no
  blocking correctness or data-safety issues. No implementation change or new beta
  build was needed for this wrap-up.
- Fresh focused verification passed: updater 166 tests with four symlink-privilege
  skips, packaging 148 tests, and GUI source Ruff/compilation without Qt execution.
  Repo precommit passed with 923 tests and five symlink-privilege skips, plus mypy
  (136 source files), Ruff, compilation, and repo/doc audits. All 12 verification
  scopes validate. The actual Inno script compiled against the tiny synthetic fixture;
  the generated fixture was removed automatically without executing setup.
- Rechecked the retained beta 2 installer against its checksum; it still matches the
  SHA-256 recorded below. Windows' per-user uninstall registration still reports
  `1.3.0`. No successful beta 2 upgrade or packaged-app launch has been verified.
- Keep the plan active and the feature separate from `master` until installer
  acceptance is resolved. The next manual step is the normal beta 2 upgrade and app
  launch, followed by the read-only installed-tree comparison in the lifecycle
  checklist. That result alone must not be presented as completion of the separate
  fresh/chained upgrade, failure/recovery, and uninstall scenarios.
- No installer, uninstaller, Qt application, production cache cleanup, or GitHub
  release was run. User-owned `output/`, projects, and the existing installation
  remain untouched. Retain the beta artifacts/manifests for acceptance; the historical
  installer copies noted below remain outside Git and were not retried for cleanup.

## Beta 1 Failure And Beta 2 Correction (2026-08-31)

- The user's beta 1 install stopped on Preparing to Install with `Unknown constant
  "userprofile"`. `OwnedSafeInstallRoot` used `ExpandConstant('{userprofile}')`, which
  is not an Inno constant. This guard runs before manifest extraction, ownership-journal
  writes, and application-file replacement, so this failure did not replace app files.
- The checkout changed to `master` during diagnosis. After explicit user approval,
  returned to `codex/bounded-updater-storage-clean-upgrades`, retaining all existing
  uncommitted work, to correct the installer and rebuild for a manual retry.
- Resolved `CSIDL_PROFILE` with the supported `GetShellFolderByCSIDL(..., False)`;
  do not create directories or depend on inherited profile environment variables.
  Validate the result and fail closed for empty or noncanonical local paths. Existing
  profile/system/project-root exclusions and ownership/deletion rules remain intact.
- Added a reviewed literal runtime-constant allowlist and profile-guard ordering coverage.
  The allowlist reproduces the original failure without executing setup; compilation
  alone does not validate runtime constant strings. These are source regression checks,
  not proof of a successful native install.
- Built `1.3.1b2` in fresh `build/beta-1.3.1b2/` / `dist/beta-1.3.1b2/` outputs.
  The beta 1 artifact's original checksum is unchanged, and its manifests remain intact.
  No agent-run app/setup/uninstaller, installed-app mutation, publication, commit, or push
  was performed for this retry.
- Both new source regressions failed before the fix and passed afterward. Packaging
  focused verification passed with 148 tests. Repo precommit passed with 923 non-Qt
  tests and five symlink-privilege skips, plus mypy, Ruff, compilation, and repo/doc
  audits. An independent review found no blocking issue in the scoped fix or coverage.
- Inno Setup 6.7.3 compiled both the tiny synthetic fixture and the real beta installer.
  A read-only Windows `CSIDL_PROFILE` lookup returned a valid local profile without
  creating a directory. Neither compile output was executed by the agent.
- Replacement installer: `dist/beta-1.3.1b2/installer/FPVS-Studio-Setup-1.3.1b2.exe`,
  260,763,149 bytes (248.7 MiB), unsigned. Its sibling `.exe.sha256` records:
  `4a0630f6964ee0f5ddfa2c0e0f360af3b0e1cc9fbb1b343e22cdd2970dcd2d7b`.
- Source, editable-package metadata, bundled metadata, and setup product version all
  match `1.3.1b2`. Static runtime asset/module checks passed. All 10,858 current file
  hashes match `build/beta-1.3.1b2/installer-inventory/current-owned-files.txt`; the
  legacy manifest matches the 17 published releases. The user's manual beta 2 install
  and packaged-app launch are still pending; this does not complete lifecycle acceptance.

## Beta Build Record (2026-08-31)

- Built the current feature worktree as `1.3.1b1`, using Python 3.10.11,
  PyInstaller 6.20.0, and Inno Setup 6.7.3. Source, editable-package metadata,
  bundled metadata, and setup product version agree. No dependencies were upgraded;
  only the editable FPVS Studio package metadata was refreshed.
- The executable and installer stages support an optional guarded `BuildLabel`.
  `beta-1.3.1b1` isolates their output from existing artifacts; default build paths
  are unchanged. Native path/junction/cleanup regression fixtures passed.
- Installer: `dist/beta-1.3.1b1/installer/FPVS-Studio-Setup-1.3.1b1.exe`,
  260,745,426 bytes (248.7 MiB). A sibling `.exe.sha256` file records its checksum:
  `22bc6e89b6f29fc1186de9c497db2e86a76623760d985d755a88d196ecc6a089`.
  This is an unsigned local candidate, not a published or authenticated release asset.
- Static checks confirmed the new updater modules, PsychoPy presentation modules,
  Python/Qt Windows binaries, fonts/licenses, and PortAudio libraries in the bundle.
  The generated current ownership inventory matches all 10,858 bundled paths and
  SHA-256 hashes; the legacy manifest matches all 17 authenticated published releases.
  Keep `build/beta-1.3.1b1/installer-inventory/current-owned-files.txt` for the later
  read-only installed-tree comparison.
- Dependency-analysis warnings were reviewed without launching the app: Tables has
  its patched dependency set in `tables.libs`, and the missing SciPy `_cdflib` and
  pycparser lexer/parser table names are stale hook references for the installed
  versions. No concrete FPVS blocker was identified; native launch is still untested.
- Packaging focused verification passed with 146 tests. Repo precommit passed with
  921 non-Qt tests and five symlink-privilege skips, plus mypy, Ruff, compilation,
  and repository/doc audits. Verification configuration validates all 12 scopes.
- Both real build stages completed; the installer and packaged app were not run.
  No GitHub release, tag, commit, push, or installed-app mutation was performed.
  The user will test the normal in-place upgrade manually. This does not complete
  the unperformed fresh-install, chained-upgrade, failure/recovery, or uninstall checks.

## Implementation Record (2026-08-30)

- Downloads are bounded to the selected asset size (maximum 4 GiB), use unique staging
  files, and share an OS lock with startup and uninstall cleanup. Guarded Windows
  handles reject hardlinks/reparse points and keep the installer unchanged between
  final SHA-256 verification and process creation.
- Startup independently schedules offline cache housekeeping before root-folder
  onboarding. The application owns updater workers, defers shutdown while cancellation
  finishes, and never hashes or waits synchronously on the GUI thread. Close, Escape,
  window close, parent destruction, and application quit have registered Qt coverage.
- The installer has native Inno reconciliation, durable pending-deletion history, and
  exact known-hash ownership. The legacy inventory was generated from all 17 public
  installers through 1.3.0: 13,286 paths and 13,658 distinct path/hash records. No old
  installer was executed. Future builds generate their own final-bundle inventory.
- Inno Setup 6.5+ is required; the actual installer script compiled with 6.7.3 using
  a tiny non-executable fixture. The fixture setup was never run and was auto-removed.
- Focused `updates`, `gui`, `packaging`, and `docs` checks passed. Repo precommit passed
  with 914 non-Qt tests, five symlink-privilege skips, source mypy, Ruff, compilation,
  and repository/doc audits. Actual Windows junction, process-lock, and pinned-file
  updater tests passed. Verification configuration validates all 12 scopes.
- Runtime lifecycle acceptance remains pending; use
  [the explicit Windows checklist](../../../packaging/inno/LIFECYCLE_TESTS.md).
  No real installer/uninstaller, Qt app, production cache cleanup, release, or remote
  branch mutation was performed. Operating-system DNS resolution cannot be interrupted
  by the cancellation event; socket reads have five-second timeouts and cancellation
  checkpoints, so a stalled resolver can delay final shutdown.
- Temporary extracted payloads and compile fixtures were removed automatically.
  Removal of the separately downloaded historical installers/extractor was denied by
  tool safety policy. These task-owned copies remain under
  `build/updater-inventory-8c2587e2fe894775be4c8caf8643c6df/`; the authenticated inventory
  and provenance are retained in `packaging/inventory/`. No user-owned `output/`, build,
  installed-app, or project data was removed.

## Non-Goals And Safety Bounds

- Do not download or install from startup checks without an explicit user action.
  Download and Install may continue from verified download to installation under
  that click's consent and the existing Save and helper acceptance gates.
- Do not change release-channel or prerelease-selection behavior except as needed to
  obtain trusted digest metadata.
- Do not set Inno `UninstallLogMode=overwrite`.
- Do not delete the currently running installer; prune it on the next successful app
  startup after the installed version has advanced.
- Keep all cleanup best-effort and logged; cleanup failure must not damage user data or
  prevent FPVS Studio from starting.

## Historical release verification (October 9, 2026)

The installation-percentage follow-up was published in
[Studio 2.4.3](../completed/release-2.4.3.md) on 2026-10-09, with a full installer
and authenticated direct 2.4.2 patch. Exact payload reconstruction, frozen updater
source, asset digests, signed GitHub release/assets and live updater selection passed.
Registered Qt, visible GUI and installed-update checks were unrun for that release.

Run the `updates`, `gui`, and `packaging` focused scopes, followed by repo precommit.
Run registered Qt coverage only when the user approves a safe visible environment.
Record any new native results against the remaining acceptance matrix above.
