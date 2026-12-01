# BioSemi Recording Companion

Status: Active

Build an independently installable Windows observer, pair it with Studio over the private lab network and gate BioSemi acquisition on new BDF records. Machine preferences belong in Settings. Preserve project files, compiled plans, serial triggers and Test Mode. See the [operator and protocol contract](../../../companion/README.md).

## Verification

Compile the Windows executable and installer. Exercise v1 from the actual Python client against the compiled peer. Cover an offline peer, wrong key, inactive and unreadable files, partial records, active recording, stalled growth, loss of the file and a new visit. Exercise the Studio launch controls and the final runtime check. Run the shared precommit checks.

On December 1, 2026 the release executable and Python client recognized both 17-channel BioSemi vendor test files replayed one record per second on Windows loopback. The 256 Hz file had 13,056 bytes per record and the 2,048 Hz file had 104,448. In both runs the header and first write remained blocked. The second write enabled launch. The cross-language tests also exercise rejected replies, replacement at the selected path, stopped writes and loss of pairing. [BioSemi sample files](https://www.biosemi.com/faq/file_format.htm)

The Windows precommit run passed 6,766 tests with 42 skips, Windows and Darwin type checks, and the repository audits. The focused non-Qt GUI suite passed 208 tests. Visible UI and two-workstation acceptance remain pending.

For the visible smoke, open a disposable BioSemi project, enable the companion in Settings > Recording and compare Home and Run at the minimum and default window sizes. Check that the recovery text fits, both buttons track recording state and Test Mode restores the usual launch path.

## Lab acceptance

On the two actual workstations, verify the installed companion and enabled Studio against a disposable ActiView recording. Open Studio before ActiView starts saving, select the BDF, let it grow, pause saving, resume, disconnect Ethernet and reconnect. Confirm the launch controls follow recording status, COM3 remains available to Studio, and the next participant requires a new selection. Measure write intervals on the lab storage and verify the five-second freshness window is appropriate.
