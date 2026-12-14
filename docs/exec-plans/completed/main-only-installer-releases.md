# Reserve installer releases for main

Status: Completed

Recording Companion belongs on `experimental/python-3.11`. Stable Studio retains
its existing BioSemi confirmation and Windows crash-report correction.

The stable source, GUI and test paths affected by Companion were restored to
their pre-Companion state. The December 7 task navigation is preserved.
The stable packaging suite checks that the experimental sources and bundled
installer are absent.

Product installer builds verify the canonical main checkout and bind the
packaged files to the build commit. The [publication procedure](../../release-publication.md)
matches the draft assets to the hosted Windows acceptance receipt.
GitHub's `installer-release` environment admits only the branch `main`.

The experimental branch still builds the standalone development executable.
On Windows, both its installer script and direct Inno Setup invocation
rejected experimental source before producing an installer. The stable
GUI-focused non-Qt suite passed 208 checks. A production build, installer
lifecycle run and publication belong to the next release.
