# Studio 3.1.8 Windows release

Status: Completed

[FPVS Studio 3.1.8](https://github.com/zcm58/FPVS-Studio-2.0/releases/tag/v3.1.8)
ships the Trigger Tester retry fix and opens current participant results workbooks
without rebuilding them. The annotated release tag points to main commit
`31984de602ab3d9aa39714ba2150e44e23f37888`. This release uses the full Windows
installer for fresh installs, updates and repairs.

## Installer and provenance

| Artifact | Verified value |
| --- | --- |
| Full installer | `FPVS-Studio-Setup-3.1.8.exe`, 282,508,296 bytes |
| Installer SHA-256 | `7f2f875d9ba7f18861f22cd03222cb9977602b750480a89c0bfc9d2b48723433` |
| Installed ownership inventory SHA-256 | `1309d1d56c9c0989025e7ae06ecfc549c060a557861e568cfc6dbabb05f20472` |
| Installed Studio executable SHA-256 | `dcae96f5d2224ccf2f35f93771475cb3256f6432b62df5284e4856ec1f20f7a8` |
| GitHub release ID | `463704581` |

All 302 frozen Studio modules matched the tagged source. The native-origin
audits passed for 485 Studio and 69 updater files. Supporting native files
matched the authenticated 3.1.7 baseline. GitHub's immutable release
attestation and the verification of all four downloaded assets passed.
The production updater selected full setup from 3.1.7, recognized 3.1.8 as
current and offered the 3.1.8 installer for an explicit repair.

## Verification

- Local precommit passed 6,749 tests with 42 skips. Packaging passed 217 tests,
  Updates passed 377 with four skips, and the focused GUI checks passed 208.
  The initial precommit encountered a transient Windows lock during a file
  replacement test. The full rerun passed in an isolated temporary directory.
- [Docs CI](https://github.com/zcm58/FPVS-Studio-2.0/actions/runs/46470968323)
  passed. The first hosted Windows job lost three workers. The
  [exact-source rerun](https://github.com/zcm58/FPVS-Studio-2.0/actions/runs/46473016811)
  used two Windows workers and verified the release commit in each job.
  Windows passed 6,763 tests with 28 skips and 24 passing subtests. Intel and
  Apple Silicon each passed 2,038 tests with 14 skips. Windows and both Mac
  architectures exchanged and reimported the project fixtures.
- [Hosted installer acceptance](https://github.com/zcm58/FPVS-Studio-2.0/actions/runs/46473063836)
  verified a fresh install, upgrade from 3.1.7, and both uninstalls. All 6,918
  installed files matched on each route, and settings and project sentinels
  survived. The installed Studio and updater checks passed. The hosted desktop
  limited one Library dialog to 1,028 × 749. The runner lacked OpenGL 2.0 for
  the planned 50-frame fullscreen playback check.
- The workstation's regular per-user installation upgraded from 3.1.7.
  Registration, packaged metadata, the installed binary and all 6,918 owned
  files matched 3.1.8. The installed executable launched a responsive window.

Local build and acceptance receipts are under `build/studio318-evidence/`.
