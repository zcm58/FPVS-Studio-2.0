# Automatic crash reporting

Status: Active

Date: 2026-10-08

## Shutdown recovery (2026-12-21)

1. Reproduce recovery from ordinary exit, delayed logging, abrupt termination
   and Python failure on the 3.1.8 tag and current 3.x source. Keep these
   synthetic checks separate from any inference about a reported incident.
2. Prioritize the session outcome over the best-effort log backlog. Retain
   the bounded exit wait, failure evidence, reporting preference and identities.
3. Persist coarse activity using the existing operation field. Keep filesystem
   work off the GUI and presentation threads. Exercise delayed logging, opt-out,
   abrupt exit and presentation cleanup before running shared verification.

The Windows reproduction used the 3.1.8 tag and Python 3.10.11 with Qt 6.11.2.
With 160 synthetic log records delayed 24 ms each, closing the visible Welcome
window normally exited with status 0. Recovery in a new process incorrectly
found an active session on 3.1.8. The same test on a disposable 3.1.8 backport
and the repaired 3.x tree found a clean record and an empty outbox. Desktop
check used 1120 × 720 at 100% scaling in the dark theme. Separate scenarios
covered a blocked log sink, a real temporary Windows file lock, persistent
storage failure, opting out between attempts, Python failure and abrupt exit.
A matching symptom alone cannot identify how any particular process exited.

The logging thread now commits the session outcome before draining pending
messages. If a single message stalls, a separate worker can finalize the
record within the original two-second budget. The final session update retries
once on I/O failure with fresh consent. The existing activity field carries
only a coarse category. No disk writes run on the presentation thread.

Source checks passed for 209 support and recovery tests, 210 focused GUI
tests, 88 focused repository tests and 77 visible Qt tests. The Diagnostics
layout checks cover 860 × 560 and 1000 × 680 in light and dark themes. The
tests used synthetic data without sending automatic reports or launching a
participant experiment. Installed release verification remains separate.

## Windows crash evidence and retention (2026-12-08)

1. Preserve the CPU model and collect a matched Windows Application Error in
   the background. Verify provider and process identity, time matching,
   denied access, redaction and the standard-user path.
2. Keep seven-day local log cleanup and extend the automatic outbox to 30 days.
   Track session activity so recovery covers a fresh failure after a long run.
   Verify older saved records, retry identity, opt-out and retention boundaries.
3. Use passive Diagnostics disclosure and background registration without
   a startup or crash prompt. Verify fresh and previously opted-out profiles.
4. Show the incident, last-seen or recovery time separately from service
   acceptance. Manually written bug reports show their draft creation time.
   Verify delayed delivery into the private issue, log and maintainer email.

Feedback must accept the optional Windows fields before an updated Studio
installer is published. Use fixture-based verification before separate,
standard-user installed Windows and staging-service acceptance. A matched
Windows event contributes bounded facts only. Raw logs and dumps stay local.

Source acceptance includes the real Windows event channel and CPU registry
query from a non-elevated Windows account. A synthetic 25-day-old event passed
through the Studio outbox, Feedback intake, private issue, downloadable excerpt
and email with distinct occurrence and acceptance times. The lookup also
preserved an access-denied status and excluded the raw process identifiers and
paths. Packaged and live acceptance are recorded below.

Focused verification passed 113 Studio tests and 58 Feedback tests, and the
Feedback Worker dry run passed. The broader Studio run passed 6,774 tests but
hit Windows fixture path limits and injected Git environment settings. All
eight affected modules passed on rerun with a shorter fixture path and isolated
Git configuration (338 passed, two skipped). Ruff, type and harness checks
passed.

### Studio 3.2.0 Windows release

[Studio 3.2.0](https://github.com/zcm58/FPVS-Studio-2.0/releases/tag/v3.2.0)
was published as an immutable full-installer release on December 8, 2026,
after production Feedback verified the new and legacy report schemas. The
published version is bound to `61d801e229a7482723867e0e296244433e0b3948`.
The non-elevated Windows bundle recovered a controlled Application Error event
and an isolated 25-day-old session at normal startup. All 95 visible Qt tests
for crash reporting and Settings passed on the native desktop.

[Hosted installer acceptance](https://github.com/zcm58/FPVS-Studio-2.0/actions/runs/48093327564)
verified 6,918 installed files for fresh setup and a full upgrade from 3.1.9,
including uninstall and preservation of test data.
[Exact-source CI](https://github.com/zcm58/FPVS-Studio-2.0/actions/runs/48092136108)
passed on Windows, Intel macOS and Apple Silicon macOS with all cross-platform
handoffs. GitHub verified the release and four asset attestations. Public update
discovery selected the full 3.2.0 setup from 3.1.9 and recognized 3.2.0 as current.
Local release evidence is under `build/studio320-evidence/`.

## Current baseline (2026-11-19)

[Studio 3.1.0](../completed/release-3.1.0.md) ships the expanded automatic error and
crash reporter. Toolbox implements the same contract in source (`8423aa0b`). The
Feedback service applied migration 0007 and enabled automatic intake. Production
Worker `07990408-e6ac-4bc7-802c-842addba62db` also supports private redacted crash-log
downloads. Staging verified private issue creation, email delivery and authenticated
log download using synthetic reports. The general Studio 3.1.0 packaged smoke and
that service test are separate from packaged end-to-end reporting acceptance.
See the [service deployment record](https://github.com/zcm58/FPVS-Studio-Feedback/blob/main/DEPLOYMENT.md).

## Local verification (2026-11-19)

Studio `313f0bd` exercised the support client, report builder, automatic reporter,
and background reporting jobs with isolated profiles and fake HTTP. The initial
selection recorded 151 passes, one Windows symlink-permission skip and three
15-second logging-child timeouts. Windows also locked a temporary PowerShell
policy probe during teardown. All three timed-out cases passed on a targeted rerun
with the original limits. The selection covered disclosure and retained opt-out,
handled and native recovery, redaction, and same-receipt retry and reconciliation.
Two additional visible Qt cases passed for startup disclosure order and persisted
opt-out with controlled transport.

Feedback `a44fa63` passed all 55 synthetic tests, with zero failures or skips.
Crash intake tests checked bounded facts, capability scope, duplicate delivery,
then one private issue and one maintainer email using mocked providers. A filename
test checked the app, incident and date for recovered unclean shutdown logs.

## Remaining acceptance

- [ ] Verify the packaged reporter in a Toolbox release that includes the
  implementation. Use isolated profiles and authorized synthetic incidents.
  Verify disclosure, retained opt-out, handled errors, next-launch recovery
  and retry with the same receipt. Confirm the sanitized issue, email and
  private redacted log for an accepted test incident.

Feedback deployed the revised private log and notification format before the
Studio 3.2.0 release. See the [service deployment record](https://github.com/zcm58/FPVS-Studio-Feedback/blob/main/DEPLOYMENT.md).

## Historical evidence

The dated notes and checklists below describe earlier states. The November 19
deployment supersedes the earlier activation blockers.

### November 19 platform implementation

The [platform automatic error and crash reporting contract](../../BUG_REPORTING.md#platform-automatic-error-and-crash-reporting)
defines the shared scope for Studio and Toolbox. It expands eligible incidents to
unexpected application errors and adds bounded hardware context, running software
versions and a short error summary to the Mac repair-style maintainer email.
Studio source now captures allowlisted session inventory in a background worker
after a one-time disclosure. Handled internal errors are staged before upload to
allow stronger correlated fatal evidence. Queued payloads retain their identity
through retries and receipt lookup. Existing saved opt-outs and older sessions
retain their original eligibility.

- [x] Update Studio capture, app and worker boundaries, schema v2 delivery, and Settings.
- [x] Verify focused synthetic recovery, fake HTTP, and native Diagnostics on the laptop display.
- [x] Verify Studio and Toolbox source sessions and schema-2 client envelopes.
- [x] Verify synthetic staging delivery and activate the production Feedback Worker.

Visible Studio path at `860x560` and `1000x680`: launch with a clean isolated profile,
review the disclosure before enabling capture, open Settings > Diagnostics in both
themes, and check keyboard navigation to the reporting checkbox. Simulate
offline delivery and opt out while the worker remains busy. Confirm the preference
on restart and that no queued reports or credentials were sent by the synthetic run.
The approved internal-display run passed 48 visible Windows tests. The GUI-focused
and documentation checks passed 183 and 13 tests respectively. The working-tree
precommit gate stopped at an unrelated existing syntax error in `Repair Mac 2.py`.

Staging acceptance created private [report 17](https://github.com/zcm58/FPVS-Studio-Feedback/issues/17)
from a synthetic incident. Cloudflare confirmed delivery of the short email to the
maintainer's mail server. Production health confirmed desktop crash intake enabled
on the reviewed Worker module. See the
[service deployment record](https://github.com/zcm58/FPVS-Studio-Feedback/blob/main/DEPLOYMENT.md)
for the migration, exact versions and receipt evidence.

### Authorized workflow

The user requested automatic crash reports emailed to their existing maintainer address
(`zmurphy@abe.msstate.edu`) and selected all installations, then requested an opt-out
feature. Settings exposes a separate Diagnostics tab, initially enabled; an existing
saved opt-out remains off. Desktop registration now runs in the background with no
browser, and the switch stays usable during connection work. The user explicitly
approved removing automatic-report browser verification; the matching service source
now uses background installation registration. Users can disable reporting at any time. Manual bug and
feature submission retain their existing per-report review/verification contracts.

Native failures are recovered at the next startup, never by networking in a fault
handler. A session snapshot records preference generation; only sessions started
while enabled in that generation are eligible, including the first launch before
background registration. Sessions while off and older historical sessions are never
backfilled. Unclean exits without native evidence are identified honestly
as unclean shutdowns, not proven crashes. Automatic reports contain app/OS version,
failure category and a bounded sanitized stack, without exception messages, research
records, environment dumps, full support logs or arbitrary attachments.

### Boundaries

- Desktop support owns per-user consent, crash session records, sanitized payloads,
  bounded persistent outbox and installation capabilities in account-local storage.
- The existing app-owned Qt lifecycle owns cancellable background registration/upload
  work. Fault handlers and GUI callbacks never perform HTTP.
- The separate `../FPVS-Studio-Feedback` repository owns installation registration,
  scoped/revocable installation credentials, transactional limits, idempotent intake,
  private issues and email. No service credentials are shipped in Studio.
- Preserve the fixed approved reporting origin, free service plan and configured
  verified recipient. Do not change project, runtime or presentation contracts.
- Crash reports share the existing global report cap; cap automatic reports per
  installation/day, with explicit retention and safe duplicate recovery.
- Reuse the PySide6 cleanup, registered pytest-qt and project-path audit skills.
  The user's earlier visible synthetic Qt approval remains applicable.

### Initial verification and progress

- [x] Inspect desktop/service ownership and confirm recipient and opt-in scope.
- [x] Run repo focused baseline (52 pass).
- [x] Implement/test service enrollment, revocation, strict intake and quotas.
- [x] Implement/test crash recovery, safe stack extraction, consent and outbox.
- [x] Wire Settings and startup through app-owned workers; register visible coverage.
- [x] Run focused/precommit and visible synthetic Qt checks plus service tests/dry-run.
- [x] Validate deployment availability and document concrete rollout status.
- Cloudflare authentication, migration and activation were pending at this stage.
- [x] Update canonical docs, clean temporary artifacts and summarize limitations.

### Opt-out follow-up

- [x] Change the desktop default to on while preserving existing saved opt-outs.
- [x] Prepare background registration, cancellation, offline/retry/renewal and GUI coverage.
- [x] Run support tests (52 pass, one existing Windows symlink skip).
- [x] Run visible Qt 6.11.2 acceptance (21 pass), including first-launch native recovery,
  responsive real worker, delayed registration, opt-out while busy, dialog close,
  interrupted shutdown, existing preferences and disabled origin. All HTTP is fake.
- [x] Obtain explicit approval for removing automatic-report service browser verification.
- [x] Apply and verify the corresponding backend registration change.
- [x] Finish opt-out repo precommit, documentation verification and temporary cleanup.

Opt-out follow-up verification: GUI focused passes 17 tests, docs focused passes ten,
and the existing Settings regression selection passes ten visible Qt tests in addition
to the 21 automatic-crash tests. Ruff, compilation, mypy (234 source modules) and
repo audits pass. The first full non-Qt run had one Windows access-denied failure at
atomic outbox replacement (2,879 passed, 11 skips); its isolated recheck passes, and
the full rerun passes **2,880 tests with 11 Windows symlink skips**. No source change
was needed between those runs. Isolated Qt dependencies and all applied service-update
helpers were removed; XML verification evidence remains under ignored `build/`.

Automatic approval review rejected running `build/opt-out-service-update.py` because
it removes the separate service's browser/Turnstile verification and allows unattended
registration, a security-boundary change requiring exact user approval. No retry,
alternate execution or backend mutation was performed until the user replied:
"Yes, you can remove browser verification." The prepared change was then applied
with that explicit authorization. Capabilities, revocation, strict payloads and quotas
remain, and manual reports retain Turnstile.

Matching service acceptance now passes **28 synthetic tests**, including no browser/
Turnstile calls for automatic registration, same-capability duplicate renewal without
extra quota, malformed/oversized registration rejection, keyed IP/metadata limits,
automatic/manual capability separation, revocation, expiry, strict payloads,
transactional report quotas and one issue/email after duplicate delivery. Both
production and staging dry-runs pass (43.36 KiB bundle, 12.38 KiB gzip). The unchanged
desktop already passed the opt-out verification above; these service-only edits do
not require another desktop or visible Qt run.

### Studio 2.4.2 delivery and initial activation blocker

The original desktop source shipped in the public
[Studio 2.4.2 release](../completed/release-2.4.2.md). That release included no new
Cloudflare authentication, migration, deployment or live email test.

The original desktop and service working-tree edits prepared opt-out and
browser-free automatic registration. Those edits did not replace the local
installed executable or change the live service.
`wrangler whoami` found no authenticated session. A restricted device sign-in was
offered to the user and expired after five minutes without authorization; no migrations,
deployments, live reports or emails were performed. Automatic intake stays false in
both service configs. A fresh limited device sign-in offered after explicit
browser-removal approval also expired after five minutes without authorization.
No migrations, deployments or live email tests were performed in this follow-up.

### Source acceptance evidence

- Service: 24 synthetic tests pass, including complete automatic issue/email chaining,
  sanitized email contents, duplicate completion, role separation, revocation/expiry,
  strict schema and transactional per-installation/global limits. Deployment dry-run
  passes with the automatic intake switch false.
- Support: crash recovery/cancellation/outbox tests include real logging child exits
  and native Qt fatal recovery. These use only synthetic account-local records.
- Visible Qt 6.11.2: worker/startup/diagnostics group passes 46 tests. Settings/recovery
  follow-up passes 91 with one pre-existing clipboard assertion blocked by Windows
  OpenClipboard access; an earlier manual feature-editor run has four analogous
  clipboard failures. The final automatic-crash acceptance module passes 16 tests, including
  700x560/700x650 off, verifying, enabled and error states, native recovery, cancellation,
  finished-consent preservation, offline revocation and paused/expired connections.
- GUI focused passes (17 tests), docs focused passes (10). Repo source Ruff,
  compilation and mypy (234 source modules) pass. The first sandboxed precommit run
  has 33 denied filesystem/PowerShell fixture failures, 2,843 passes and 11 symlink
  skips; the permission-correct rerun passes with 2,876 tests and 11 symlink skips. These checks never use offscreen Qt.

### Initial implementation owners and manual smoke

Desktop source: `app/main.py`, `support/diagnostics.py`, `support/client.py`, new
`support/crash_reporting.py`, `gui/application.py`, `gui/controller.py`,
`gui/settings_dialog.py`, and new `gui/crash_report_controller.py`. New unit/registered
GUI modules are `test_automatic_crash_reporting.py` and `test_crash_reporting.py`.
The separate service changes HTTP/verification, migration/storage, delivery, tests,
configs and its README/deployment record. Existing manual reporting/feature requests,
project formats, authoring, runtime and engine contracts remain intact.

Visible manual path after approval/release/activation: open Settings > Diagnostics at
the existing Settings minimum/default size in both themes and confirm reporting on
without a browser; reproduce a synthetic unexpected exit, restart and inspect
the maintainer email/private issue. Test offline queuing and disable during delivery;
confirm the preference stays off on restart and queued files are discarded. Current
local tests stub network/browser and never enroll the user's actual installation.

Downloaded isolated Qt dependencies and four temporary service patch helpers were
removed after testing. Ignored XML reports retain the visible verification evidence.

### October 9 remote integration

Studio crash fixes and opt-out reporting were committed as `b3d5328`, then integrated
with remote reporting lifecycle and whole-project upload commits `c62a913` and
`0fec897`. The only textual conflict was the completed-plan inventory; both entries
are preserved. The imported upload plan's status declaration was corrected to the
repository's required format.

Merged verification: repo focused passes 52 checks, documentation focused passes ten,
verification configuration passes all 14 scopes, and changed-file Ruff/compilation,
mypy over 234 modules and repository audits pass. All 78 selected visible Qt 6.11.2
tests pass, covering crash reporting/recovery, worker/native cleanup, data-sharing and
upload dialogs, and welcome startup status. Network responses and settings are isolated.
Evidence remains in ignored `build/merge-studio-visible.xml`; isolated Qt dependencies
were removed.

The full non-Qt suite finishes with 2,918 passes, 11 Windows symlink skips and one
existing serialization assertion failure: after two injected Windows lock errors, the
real atomic replacement needed one additional retry, so the test counted four rather
than exactly three attempts. The save succeeded with the expected updated data and
production's bounded retry intact. All eight serialization cases pass in a fresh
recheck (`build/merge-serialization-recheck.xml`). No unrelated project-I/O or test
change was added, and the original full gate's failed result is retained here.
This source integration does not activate live crash intake or release an installer.

### October 9 reliability follow-up

The 2.4.4 fix serializes local preference writes independently of blocked HTTP and
rejects stale load/network results. Logging budget or sink failure retains the active
session snapshot until actual shutdown. Synthetic support and visible GUI checks cover
blocked delivery, rapid toggles, shutdown persistence and later crash recovery.
The canonical contract remains in [Bug reporting](../../BUG_REPORTING.md).

### October 27 diagnostic reliability follow-up

The approved scope contains four narrow fixes: tolerate disappearing owned logs
during rotation and collection; defer only the session whose native trace cannot be
read safely; retain safe error-class/HTTP-status details in local reporting warnings;
and redact quoted credentials and complete bearer tokens. Consent, automatic payloads,
retry identity, storage budgets and presentation behavior retain their current contracts.

The implementation uses synthetic local files and fake HTTP. Regression checks cover
concurrent disappearance, access errors, healthy-session recovery and later retry,
diagnostic privacy, and quoted/escaped credential values.

Verification passed: 115 support/coordinator unit cases with one Windows symlink
permission skip, GUI focused (95), docs focused (10), and all 14 verification scopes.
The four-worker precommit gate passed Ruff, compilation, mypy over 245 source files,
repository audits and 3,747 non-Qt tests, with 12 Windows symlink-permission skips in
437.00 seconds. Registered GUI coverage adds reporting-status and cancellation cases;
Qt execution, live reporting, physical hardware and service activation were not run.
The existing Settings > Diagnostics manual smoke path remains applicable. This work
does not establish a cause for the earlier unreproduced launch-screen hang.
