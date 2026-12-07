# Studio 3.1.9 Windows release

Status: Active

Release the Windows crash-report classification fix, preserve completed workbooks
when an export fails, and preserve working settings and stimuli after a failed
study revision. Use the published 3.1.8 ownership inventory for the direct
3.1.8 to 3.1.9 patch.

1. Run the crash recovery and study-data regression tests, local precommit,
   and exact-source Windows and macOS checks. Two Windows pytest workers
   completed the equivalent 3.1.8 hosted suite after four workers lost processes.
2. Build full and patch installers from clean main. Verify bundle provenance,
   the update manifest, all checksums and the packaged native file origins.
3. Exercise fresh setup, full upgrade, direct patch and uninstall on hosted
   Windows. Check the installed inventory and preservation of user data.
4. Publish the accepted immutable release, verify all asset attestations and
   check the production updater for 3.1.8, 3.1.9 and same-version repair.
