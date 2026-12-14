# Sync experimental Studio with main

Status: Completed

Merged main through c3b528d into experimental/python-3.11 from d3daf5a.
Recording Companion stays on experimental with Python 3.11. The main-only
installer policy remains in force. No installer or release was produced.

Main's completion checks run in project_config_storage against the active
project. Participant and group workbooks use the same history validation as
the fixation report. Both launch surfaces retain their shared preparation
and recording checks. The document keeps the opened revision for save review.

Windows precommit passed with 6,959 tests, 49 skips and 24 passing subtests.
The GUI focused route passed 214 tests without Qt. Full sessions, selected
sessions and runs matched main byte for byte in 24 synthetic comparisons
at 60 and 120 Hz. No playback or physical timing checks were performed.

Visible smoke path, not run here — open Settings at 860x560 and 1000x680,
check Diagnostics and Recording for clipping, then verify the Tools menu
offers Recording Companion. With synthetic visits, cancel a completed config
export and retry it. Verify that a tie in completion times blocks export.
