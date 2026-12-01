# EEG Recording Companion

Status: Active

Companion 1.3 adds shared-folder transport. Windows loopback tests cover all
three recording formats, stale signed replies and loss of the folder. A synthetic
BioSemi visit exchanged challenges through a disposable directory on the ABE SMB
share with Studio and the compiled peer running locally. Repeat the pairing,
pause and disconnect checks on the physical workstation pair before collection.

The Tools setup flow exports the standalone Windows installer to Desktop or USB.
Companion 1.2 accepts authenticated setup checks independently of a visit. On
Windows, the compiled peer accepted the check during an active visit without
changing the selected recording or extending visit ownership. All 24 focused
protocol and export tests passed. The visible setup and affected menu tests
passed all 19 cases, including both PC tabs, save/cancel, connection feedback
and machine settings. The independently built Studio preview contained the
same installer bytes as the copy on the transfer drive.

For a visible smoke, open Tools > Recording Companion in a project. On the
Recording PC tab, cancel once and then save to a USB drive. On the Stimulus
PC tab, try an incomplete address, then check valid credentials, save the
verification preference and reopen the tool. Confirm both tabs fit at minimum
size and test connectivity before starting a live recording.

Build an independently installable Windows observer, pair it with Studio over the private lab network and gate BioSemi and Brain Products acquisition on fresh signal records. Machine preferences belong in Settings. Preserve project files, compiled plans, serial triggers and Test Mode. See the [operator and protocol contract](../../../companion/README.md).

## Verification

Compile the Windows executable and installer. Exercise v1 from the actual Python client against the compiled peer. Cover an offline peer, wrong key, inactive and unreadable files, partial records, active recording, stalled growth, loss of the file and a new visit. Exercise the Studio launch controls and the final runtime check. Run the shared precommit checks.

On December 1, 2026 the release executable and Python client recognized both 17-channel BioSemi vendor test files replayed one record per second on Windows loopback. The 256 Hz file had 13,056 bytes per record and the 2,048 Hz file had 104,448. In both runs the header and first write remained blocked. The second write enabled launch. The cross-language tests also exercise rejected replies, replacement at the selected path, stopped writes and loss of pairing. [BioSemi sample files](https://www.biosemi.com/faq/file_format.htm)

The Windows precommit run passed 6,766 tests with 42 skips, Windows and Darwin type checks, and the repository audits. The focused non-Qt GUI suite passed 208 tests. Visible UI and two-workstation acceptance remain pending.

For the visible smoke, open a disposable BioSemi project, check the companion preference in Settings > Experimental and compare Home and Run at the minimum and default window sizes. Check that the recovery text fits, both buttons track recording state and Test Mode restores the usual launch path.

## Lab acceptance

On the two actual workstations, verify the installed companion and enabled Studio against a disposable ActiView recording. Open Studio before ActiView starts saving, select the BDF, let it grow, pause saving, resume, disconnect Ethernet and reconnect. Confirm the launch controls follow recording status, COM3 remains available to Studio, and the next participant requires a new selection. Measure write intervals on the lab storage and verify the five-second freshness window is appropriate.

For BrainVision, exercise both TriggerBox and parallel configurations. Check a Recorder 1 `.vhdr` and Recorder 2 `.bvrh` during live acquisition. Verify header-only and marker-only edits keep launch blocked, stopping the signal stream expires readiness and changing the recording system requires a new selection.

The 1.1 Windows installer was built and the production client and compiled peer replayed the
[MNE Recorder 1 fixture](https://github.com/mne-tools/mne-python/tree/main/mne/io/brainvision/tests/data)
and [Brain Products Recorder 2 fixture](https://github.com/brain-products/bvrf_reader/tree/main/tests/fixtures).
The expected signal frame sizes were 64 and 12 bytes, respectively. Each unlocked only on
the second observed complete frame. The new Studio client also verified a replayed BioSemi
recording using the original companion 1.0 executable and blocked BrainVision with that version.
The 1.1 branch precommit passed 6,774 tests with 42 skips. All 14 focused companion tests passed on Windows. Live two-PC acquisition and visible GUI checks remain pending.

## Synthetic edge checks for 1.1.1

On Windows, the compiled file monitor passed 300 seeded write, poll and reselect steps per
format, using two visit folders with identical filenames. In-place truncation required a
new selection. The UDP tests checked recovery after a recording pause and isolation from
a competing visit. A launch-boundary smoke used the actual Studio client and a stub
playback engine. Each format dispatched once in five attempts: no selection, one write,
two observed writes, file loss and peer shutdown.

Before the fixes, both BrainVision readers retained readiness if a header changed numeric
encoding or channel count while preserving frame size. Studio could also accept a different
displayed filename during its final network check or leave the button disabled after refreshing
an expired status. Regression cases now cover all three outcomes. The wire protocol and pairing
preferences are unchanged. Physical two-PC acceptance remains open.

All three formats also passed a Windows sparse-file check beyond 4 GiB. An exclusive
sharing lock cleared readiness, and releasing it required two new observed writes.
The final focused run passed 99 tests. Repository precommit passed 6,784 with 42 skips.

## Studio availability

Only BioSemi ActiveTwo projects expose the experimental launch check. Other hardware
choices keep the saved preference inactive. A manual enable requires Yes in Settings
or Tools. Test Mode bypasses the gate. During playback Studio suspends polling,
discards pending results, and hides recording status until the next launch check.

## Companion version guidance

Compare the version returned by the paired recorder with the installer Studio
can export. Carry the version in the authenticated status or link response so
it adds no polling round trip. Keep updates advisory and make transfer to the
recording PC an explicit user action. Check old peers, future versions, both
transports, installer export and uninterrupted launch verification.
