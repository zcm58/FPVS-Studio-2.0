# Publish a stable Windows installer

Run these commands from the clean Studio release checkout on `main` using its build environment. The publication helper accepts a Windows Studio build whose commit still matches GitHub's `zcm58/FPVS-Studio-2.0:main` and its pushed, annotated `vX.Y.Z` tag. Set the version and complete the [installer build and DLL audit](PACKAGING.md#direct-patch-releases) first. Keep the labeled `build` and `dist` output together. The source receipt, ownership inventory and DLL audit stay with the build.

## Stage the release

Prepare reviewed release notes. Stage the installer, update manifest, any declared direct patches, and their checksum sidecars. Running the same command again resumes missing uploads. A conflicting asset stops staging for investigation.

```powershell
python scripts/publish_studio_release.py stage --build-label release-candidate --notes-file build/release-candidate/release-notes.md
```

Omit `--build-label` for an unlabeled build. Use the three hashes and source commit in `build/release-candidate/installer-inventory/installer-source.json` to dispatch the [Windows installer acceptance workflow](PACKAGING.md#hosted-windows-installer-acceptance) on `main`. Complete the existing exact-source CI and release checks. The `installer-release` GitHub environment must admit only the `main` branch. For branch policies select the branch type and allow zero tag policies.

## Publish the accepted draft

Supply the GitHub run ID for the successful **Windows installer acceptance** run. This command publishes the draft immediately after it verifies the current canonical main and tag, the local build, the hosted receipt for that workflow attempt, every accepted asset’s identity and digest, and the repository’s immutable-release setting.

```powershell
python scripts/publish_studio_release.py publish --build-label release-candidate --acceptance-run 123456789
```

The helper checks the published release attestation and each local file against GitHub. If publication succeeded but a later verification failed, retry with the same input while the source and acceptance evidence are current. Retain the full hosted acceptance artifact and build receipts and complete the post-publication updater checks. A newer main tip needs a new build and acceptance from that revision.

The environment policy applies to the hosted job. The local helper uses the publisher’s existing GitHub permissions. Repository administrators control direct access to GitHub’s release API and web interface.
