# Studio 3.1.9 Windows release

Status: Completed

[FPVS Studio 3.1.9](https://github.com/zcm58/FPVS-Studio-2.0/releases/tag/v3.1.9)
uses annotated tag `v3.1.9` at `bfc10cd8a673c9fc23ca5b089fbe441eb9e49cd4`.
The requested public notes are “Minor bugfixes regarding crash reporting”.
Studio distinguishes a recoverable Windows COM diagnostic from a native fault.
This release also preserves existing workbooks on failed exports and working
settings and stimuli on failed study revisions.

## Windows artifacts

| Artifact | Bytes | SHA-256 |
| --- | ---: | --- |
| Full setup | 282,513,616 | `a8f4d6c3a66978325e140fbdf6a1587b27f133b15104f894ff22fd94e19029a3` |
| Direct patch from 3.1.8 | 72,782,493 | `c65e1869cc7b8af2bdb0a8713fc56808a767565ede53bae3db219a2a07987edc` |
| Update manifest | 435 | `8a62c888dba29ecd3510c49de2d16ca449051cc9c887b231cf908fcd1b98448a` |

The authenticated 3.1.8 ownership inventory has SHA-256
`1309d1d56c9c0989025e7ae06ecfc549c060a557861e568cfc6dbabb05f20472`.
The 3.1.9 inventory has SHA-256
`9a318fcf96d9a9ba20053cbe871105ab2c32ad39a20dbde82c0e5722d5826996`.
All 303 frozen Studio modules and the 26 Studio modules in the updater
matched the release source. All 485 supporting Windows binaries matched 3.1.8.

## Verification

- Local Python 3.10 precommit passed 6,802 tests with 42 skips. Focused
  packaging passed 246 tests. Focused updater checks passed 377 with four skips.
- With fixed inputs and timestamps, all 39 uncompressed parts of four synthetic
  workbooks matched 3.1.8. Given the same seeds and run IDs, 24 condition run
  specifications and six session plans matched byte for byte at 60, 60.02
  and 120 Hz.
- [Windows installer acceptance](https://github.com/zcm58/FPVS-Studio-2.0/actions/runs/47905846936)
  compared all 6,918 target files after fresh setup, full upgrade, and direct
  patch from 3.1.8. All three uninstalls passed. Settings and project sentinels
  survived the upgrades. The hosted desktop limited one Library dialog size,
  and its OpenGL driver could not exercise fullscreen playback.
- [Exact-source CI](https://github.com/zcm58/FPVS-Studio-2.0/actions/runs/47904818049)
  passed 6,816 Windows tests with 28 skips and 24 passing subtests. Intel and
  Apple Silicon macOS each passed 2,038 tests with 14 skips. Both Mac exports
  were verified on Windows and reimported on their original architectures.
  The [documentation build and deployment](https://github.com/zcm58/FPVS-Studio-2.0/actions/runs/47904817968)
  also passed.

## Publication and update selection

GitHub published immutable release `472813239` on December 7, 2026 at
20:24:44 UTC. All six published assets passed GitHub attestation verification.
The installed 3.1.8 updater selected the direct patch from the public release
and selected full setup when explicitly requested. The packaged 3.1.9 updater
recognized 3.1.9 as current and offered the full installer for repair. Every
selected asset ID, size and SHA-256 matched GitHub. These discovery checks
left the workstation installation at 3.1.8.

The release checkout retains the authenticated baseline, inventory, build and
publication receipts, and hosted lifecycle and public updater evidence under
`build/studio319-evidence/` and `build/studio319/installer-inventory/`.
