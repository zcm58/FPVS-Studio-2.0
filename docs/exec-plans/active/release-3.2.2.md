# Studio 3.2.2 Windows release

Status: Active

- Build from canonical main with the retained Python 3.10.11 environment.
  Refresh only Studio metadata. Preserve immutable release inputs and the
  installer source, target inventory, DLL receipts and signed release evidence.
- Ship full setup and direct patches from 3.2.1 and 3.1.8. Verify the exact
  published inventory for the 3.1.8 exception. Check the existing updaters
  against the release manifest and verify normal full-installer fallback.
- Run packaging and source checks, native smoke and fresh installation.
  Test both upgrade routes from both original releases on disposable Windows.
  Verify uninstall, retained files, project and settings sentinels.
- Stage the stable draft under the annotated tag, publish only the accepted
  bytes, verify the public attestations, then record hashes and run links.
