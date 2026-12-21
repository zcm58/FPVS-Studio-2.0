# Studio 3.2.2 Windows release

Status: Completed

[FPVS Studio 3.2.2](https://github.com/zcm58/FPVS-Studio-2.0/releases/tag/v3.2.2)
ships a full installer and direct Windows patches from 3.2.1 and 3.1.8.
The annotated tag points to main commit
`ec6811b58315001a1e96f8dbbdf91a847fa39795`. The release improves update
discovery, shutdown diagnostics, display checks, Setup and image-order exports.

## Build and compatibility

The release used CPython 3.10.11, PyInstaller 6.20.0, PySide6 6.11.2,
PsychoPy 2026.1.1, NumPy 2.2.6 and Inno Setup 6.7.3. Only Studio package
metadata changed in the retained environment. The build label was `release-322`.

| Windows artifact | Bytes | SHA-256 |
| --- | ---: | --- |
| Full setup | 282,562,709 | `6da6c59dace784d8caa571348521f8d416d8b6ee79665a89fc675f21d89bef24` |
| Patch from 3.2.1 | 72,838,025 | `2fee333abc975e7b1e8492105ae46e7b0c4d997982f52449c42f011caeed848b` |
| Patch from 3.1.8 | 72,838,807 | `8d85f2073871bce334a5fba1c74685109c55f6f8acf2d2641ee24fbece77f570` |
| Update manifest | 760 | `d0501dd0a3bdfd16a9b484d208517a0d19413abf4397fe5c251465e90d0d49f7` |

The exception to the same-minor-version rule applies only to 3.1.8 → 3.2.2
and requires the original 3.1.8 inventory digest. Both baseline installers
passed GitHub release and asset verification. SHA-256 values for the original
and final ownership inventories follow.

| Version | GitHub release ID | Inventory SHA-256 |
| --- | ---: | --- |
| 3.1.8 | 463704581 | `1309d1d56c9c0989025e7ae06ecfc549c060a557861e568cfc6dbabb05f20472` |
| 3.2.1 | 479885893 | `3d214ff63b50ef5dc63d0386c04dfeaa90a8479f1616aeafa673bbc9e99d7be3` |
| 3.2.2 | 490705830 | `ae7114c377010623a47df648ddea291e1eee1a391460894be0bfe88816a92723` |

Independent file checks reproduced all 6,918 target files from each baseline.
The 3.2.1 patch adds or replaces 14 files and the 3.1.8 patch adds or replaces
15. Both retire eight obsolete metadata files. All DLLs and Python extensions
matched across the three releases.

## Local verification

- Precommit passed 6,976 tests with 42 skips. Focused packaging passed 248
  tests and updater checks passed 377 with four skips. Platform and version
  requirements and Windows link permissions account for skipped tests.
- All 309 packaged Studio modules and 26 packaged updater modules matched
  the tagged source. The native origin checks covered 485 Studio and 69 updater
  files. The 13 update modules in each of the six frozen programs matched the
  same implementation. All three helpers reported their own release version.
- The Windows packaged smoke passed, including 59 simulated online states,
  dependency checks and Settings layout. The separate updater UI exercised
  repair and recovery with network and installation disabled.
- All 15 isolated Inno lifecycle steps passed. These included a damaged baseline,
  an unexpected file collision, hardlinks and junctions, forced failure,
  retry, repair and uninstall. Six user data sentinels and the production
  uninstall registration were unchanged.
- Three windowed source runs used the release smoke fixture, a temporary
  profile, a 640 × 480 decorated window, the foreground event keyboard and a
  null trigger backend. Strict timing was disabled. At a 60 Hz target all 150
  stimulus frames completed. Per-run estimates were 59.998, 59.968 and 60.000 Hz.
  The largest playback interval was 17.10 ms and none exceeded 25 ms.
  The first and third runs each logged one warmup interval above 25 ms
  (25.94 and 26.74 ms). No participant sessions or project records were created.

## Hosted verification

[Source CI](https://github.com/zcm58/FPVS-Studio-2.0/actions/runs/50727419333)
passed all six jobs on the release commit. Windows passed 6,990 tests with 28
skips and 24 passing subtests. Intel and Apple Silicon macOS each passed 2,053
tests with 14 skips. Windows verified both Mac exports and each Mac verified
the returned project.

[Windows installer acceptance](https://github.com/zcm58/FPVS-Studio-2.0/actions/runs/50728933163)
verified the signed original releases, both baseline inventories, all eight
draft assets and the exact release revision. All five paths produced the
same target inventory. Each uninstall passed. Settings, templates, run files,
logs and unrelated files survived all four upgrades and their uninstalls.

| Starting point | Installation | Final files | Obsolete owned files | Updater repair check |
| --- | --- | ---: | ---: | --- |
| Clean Windows | Full setup | 6,918 | 0 | Passed |
| 3.2.1 | Full setup | 6,918 | 0 | Passed |
| 3.2.1 | Direct patch | 6,918 | 0 | Passed |
| 3.1.8 | Full setup | 6,918 | 0 | Passed |
| 3.1.8 | Direct patch | 6,918 | 0 | Passed |

The hosted desktop capped the Library window at 1028 × 749 and could not
open an OpenGL 2.0 fullscreen surface. The local packaged build passed the
1040 × 760 Library check and completed 50 of 50 fullscreen Test Mode frames
at 1920 × 1080. The fullscreen probe measures completion. It does not certify
physical display timing, keyboard latency or EEG marker delivery.

## Publication and public updater checks

GitHub published the immutable release on December 21, 2026 at 04:54:57 UTC.
The release and all eight assets passed attestation verification. Both patch
downloads and the full installer passed Studio’s own download and cache reuse
checks in temporary storage. All eight public files matched the accepted asset
sizes and SHA-256 values.

The 16 update scenarios passed with both local release inputs and the public
feed. With either authentic inventory the helper selected the corresponding
direct patch. Missing or mismatched inventories, unlisted source versions,
repair and explicit full requests selected full setup. The separate full-file
scan verified both clean copies and selected setup after a controlled change
to each test executable. The normal helper checks the inventory at discovery
and the installer verifies payload compatibility before writing.

The workstation’s installed 3.2.1 updater saw no update while the draft was
private. Both its Studio and standalone checks selected the 3.2.1 patch after
publication. Its full request selected setup. The packaged 3.2.2 helper saw
no newer update and offered full setup for repair. The workstation installation
remained at 3.2.1.

The release checkout retains the paired `dist/release-322/` bundle and
installers, `build/release-322/installer-inventory/` and the verification
reports under `build/release-322/`. The hosted archives and receipts are under
`build/release-322/acceptance-50728933163-1/`.
