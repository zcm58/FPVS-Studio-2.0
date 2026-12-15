# Experiment Library

The Library installs complete `.fpvsbundle` projects as independent, editable local
copies. Operators launch them from Studio and can explicitly review and
[update an installed version](#project-version-checks). Individual-condition
imports, trigger-code remapping during a merge and condition setup drafts belong
to Phase 2 of the [execution plan](exec-plans/active/private-experiment-library.md).

Generic bundle import, review and export reject executable/script, shortcut, web
active and nested-archive payload extensions beneath `stimuli/` before extraction
or export. Ordinary text/CSV sidecars and images remain supported. Library preparation
applies a stricter [payload inventory](#local-payload-validation). Filename checks
alone cannot establish the safety of arbitrarily renamed file bytes.

## Desktop workflow

### Upload a project for review

**File > Export > Upload Project for Review...** is available to normal Studio
users. Bundles up to 64 MiB can be submitted without connecting a Library account.
For larger bundles, connect Studio to your personal OpenFPVS account with an
active lab PI role. The prepared bundle must be smaller than 2 GiB
(2,147,483,647 bytes maximum). Your administrator reviews submissions of either size. The
title and description come from the current project. Enter your name/contact,
confirm sharing permission and choose **Upload for Review**. That one action saves,
prepares and uploads the whole project. The dialog is minimum `760x600`, default
`820x660`. **Files** holds the optional inventory; **My Uploads** refreshes decisions.
To see a completed upload on the website, select it in **My Uploads** and choose
**Copy Linking Code**. In **My account > My experiments**, open **Link a Studio
submission** and paste the code within 15 minutes. This links one upload to the
signed-in account. The upload's contact email does not set ownership.

Preparation copies all conditions, required stimulus pools/variants, bound tasks,
and modifier dependencies into an ordinary runnable experiment
bundle. The original project is unchanged. Participant history, results, logs,
credentials and unrelated tasks are excluded by the existing clean exporter.
This workflow does not add condition merging to the existing Library importer.

Submission uses `/submissions/v1` and `/submissions/v1/<UUID>/bundle`; the
private OpenFPVS project owns its additive review schema and GitHub writes. Uploads
over 64 MiB stream to the private review draft over a secure WebSocket. The UUID,
metadata, byte size and SHA-256 remain fixed on an
exact retry; confirmed requests cannot have their bundles replaced. Cancel or an
uncertain upload retains prepared files and **Retry Upload** reuses them. Preparation
that finishes just before cancellation is also retained for the next Upload
action; cancellation never starts delivery automatically. An independent
OS-protected upload token allows only this computer/user's uploads and status. It grants
no Library or administrator access. **My Uploads** remains available after a
restart with the same OS credential; resuming upload from retained preparation
is currently an in-session operation. A new submission has a new UUID and review.
**New Upload** uses the currently selected project's root, save operation, title and
description, and requires fresh sharing permission. Earlier attempted preparation
retains its exact bytes and author identity. Upload HTTP 401/403 reports an upload
authorization failure while preserving its identity and unrelated Library enrollment;
it cannot rotate credentials and retry under a different owner.

After a complete upload, OpenFPVS emails the administrator with GitHub/admin links.
Delivery failures preserve the submission and retry with a stable email idempotency
key and bounded backoff. The administrator's **Experiments** tab offers protected
bundle download, rejection and **Review & publish on GitHub**. Validate and test the
project, then publish that same draft on GitHub. Catalog/status refresh reconciles
the exact published asset automatically. Signed bundle validation remains required;
unvalidated, incomplete, altered, rejected and withdrawn assets stay withheld.
Accepted entries retain the ordinary strict experiment catalog and importer.
Approval publishes only those reviewed bytes; it never grants ongoing publishing
permission or experimental results-upload access. The Library audience remains
the existing lab-code/account audience.

Bundles are stored as draft Releases in the existing private GitHub repository.
Publishing the draft enables its exact validated asset through a D1-backed accepted
catalog overlay; the ordinary committed catalog
continues to use the existing maintainer publisher. Both sources require current
published asset IDs, sizes and digests. Browsing requests read-only installation
tokens. Review uploads/publication require separately requested Contents write
tokens restricted to the same private repository and explicit server activation.
Neither the GUI nor submitted projects receive GitHub credentials.

The existing enrolled `/v2/submissions` condition API remains available for older
clients, with its original lab permission and explicit acceptance rules. New project
items use `submitted-<UUID>`; legacy `reviewed-<UUID>` safety proofs stay single-condition.

Service activation requires App permission, the additive migration and deployment
as documented in the private project's README. The review service was activated
with Studio 2.3.0; see the [release record](exec-plans/completed/release-2.3.0.md)
and [implementation history](exec-plans/completed/condition-library-review.md).

Visible manual smoke: at minimum size, select a long-named condition, prepare it,
review dependencies, cancel/retry a submission, and check **My Uploads**. Select
a completed upload and verify that the copied code links it in My experiments. Confirm
normal developer publishing and ordinary local exports still work. Run the
registered `tests/gui/test_library_submission_dialog.py` only in an approved
visible environment. Website synthetic checks use 1280px and 360px.

Open **View > Experiment Library...** in the main window, or choose **Create Project >
Download from library** from Welcome or Home. Create Project also offers **Create
manually**, followed by the existing category, template, name and folder steps. Back
returns through those steps without discarding a manual draft. Selecting the Library
opens the browser without creating an empty project; cancelling leaves projects intact.

**Public projects** are available from the managed OpenFPVS service with an
internet connection. They require no account, computer code or lab membership.
**Lab projects** shows the connected user's authorized experiments and applies
the lab's browse and download permissions. Expand the connection controls in
that section to connect a new computer. **Settings > Workspace > Manage Library
Access…** leads to those controls. One search and one project action work across
the available sections. Public availability is independent of lab connection
and credentials. Other configured services continue to use their lab catalog.

This machine enrollment covers every experiment currently granted to the lab; no
per-experiment access code is required. Data Sharing & Comparison reuses that saved
identity to find authorized studies by name. It keeps separate Results permissions
and approval while removing repeated lab-code and project-ID entry. No reusable
code is persisted. See [Data sharing](DATA_SHARING.md) for the connection workflow.

Startup offers an optional OpenFPVS connection when this OS user has no saved
Library enrollment. Select **Sign in to OpenFPVS**, generate a one-time computer
code in the browser and paste it into Studio. **Continue offline** leaves local
experiments available. Saved enrollment skips startup setup without contacting
the service. Existing code-connected computers keep their lab and access level.

Enrollment is stored for the current OS user on that computer. Other user profiles
enroll separately. The code itself is not retained as the device credential. Search
by title, description, or category. The summary shows the project title, download
size, minimum Studio version, and condition count. Studio reads the count from
the selected bundle's signed metadata without downloading it. Entries whose
metadata is unavailable, including view-only lab entries, show **Not listed**.
Each opening or Refresh fetches current availability and scans projects under the
configured Studio Root Folder in a worker. A recorded installation of the same or a
newer release marks the project **Installed** in the list and disables downloading.
An older release is marked **Installed · update available**. **Review update…**
opens an older installed project's version dialog. Unlinked copies matching the exact
project ID (including bundle collision suffixes) or title show **Review existing
project…**; this is a review candidate, never an automatically inferred Library link.
The explicit link/version review must finish before an update can be downloaded.
Existing duplicates are retained, including their edits and participant data.
Public imports retain their public Library association for version checks without
enrollment. Existing lab associations keep their original scope.

The service matches lab catalog entries to live GitHub release assets using asset
ID, filename, size and SHA-256. Public catalog entries come from explicit release
listings with active safety evidence. Public downloads recheck the listing and
evidence while obtaining the asset. Unlisting or safety withdrawal removes the
public entry. Transfer failures show an error and leave local copies intact.
The Library displays every available version and labels releases by version in
the list when they share a title.
Experiments requiring a newer Studio version show the minimum version and a
disabled **Studio update required** button. Long list titles remain accessible in
the tooltip and the full summary.

The **FPVS Oddball Demo** uses 12 original grayscale object silhouettes shared
between conditions and red and green versions for the oddballs. Studio shows two
sample oddball cycles per condition before download for the public 1.0.0 release.
Each condition repeats once in each of three blocks. One run has 48 oddball cycles
and lasts 40 s at the nominal 6 Hz base and 1.2 Hz oddball rates. The cross changes
from white to blue four times per run, and the participant presses Space. Use
Experiment Test Mode to try the imported project without EEG equipment.
Maintainers can prepare the versioned release with `scripts/create_color_oddball_demo.py`
and the ordinary Library publication and validation workflow. Run
`python -m scripts.create_color_oddball_demo --previews-only src/fpvs_studio/assets/oddball-demo`
to regenerate the two Studio preview strips from the same stimulus artwork.

**Download and set up experiment** verifies the payload, then enters the ordinary
project-bundle review. Select the configured Studio Root Folder if necessary and confirm
the destination. Installation is rechecked before and after transfer and at the import
commit. Only explicit project updates may create a newer separate copy; plain Library
downloads cannot add another installed experiment. Ordinary local bundle imports retain
their collision-safe naming. When a project is
open, the current Save/Discard/Cancel and launch-state guards run before the handoff.
The import reuses the normal display-settings review and opens the local project.
Review Setup, including display geometry, timing and desired triggers, before use.
Ordinary production preflight and hardware checks still apply.
Newly prepared Library bundles explicitly use `COM3` until a serial-port editor is
added. This temporary publishing policy replaces the source port even when it is
blank, unset or customized; it does not change ordinary local bundle exports or
previously downloaded projects.

Cancel or Escape during a download waits for the active read to stop; no import starts
after cancellation. Permission and disk-full failures identify the required storage
fix; archive validation errors retain their actionable message in the Library view.
During Library project extraction, **Cancel setup** requests cleanup
and keeps progress alive until the worker finishes. An import that has already committed
is retained and reported as a successful local project even if Cancel arrives too late.
Closing Studio cancels app-owned work and defers teardown until the worker threads exit.

**Disconnect this computer** revokes its device access, removes the local credential,
and clears recognized Library cache files. Network failure retains retryable connection
state; an already-revoked credential can still be removed. Previously installed projects
remain editable and usable offline. Disconnecting cannot remove copies on other machines.
A protected Library request rejected with HTTP 401/403 removes that device's local credential
and returns the Library to its connection fields. Reconnecting creates a fresh token;
it never reuses revoked access. A rejected invitation preserves its pending token for
idempotent retry, and ordinary network failures preserve existing enrollment.

## Website browsing and downloads

The [OpenFPVS Experiment Library](https://openfpvs.com/library) uses your personal
account. Enter the lab code from your PI in **My account > My labs**. Members can
browse and download their labs' experiments, with separate reference pages for each
published version. PIs manage standard members in their own labs. The OpenFPVS
Administrator can manage roles and experiment ownership across labs.

Individual accounts sign in with an email address and password. Email links
verify new accounts, help existing users set their first password, or recover
access. **My account** manages the profile, password, labs, saved versions and
linked Studio uploads. For the desktop entry point, see [Settings](GUI_WORKFLOW.md#settings-appearance-and-layout).

The dedicated **Administrator Login** is at `/admin`, with `/admin/sign-in` as an
entry alias. After provider configuration, the sole OpenFPVS Administrator uses
their email and chosen password to open **Administrator dashboard** directly;
navigation shows **Administrator** only after server confirmation. The existing
email-link route also lands administrators on that dashboard, while researchers
retain their account page. **Forgot password?** uses provider-managed email recovery.
Missing password configuration explicitly disables password actions and leaves the
email-link option available. Browser sessions last seven days; passwords and provider
tokens are not stored in browser storage.

Firebase Authentication on the no-cost Spark plan owns the administrator password.
The Cloudflare service pins the administrator email, Firebase UID and numeric Google
project number, requires an enabled verified profile, and rechecks encrypted
password-session credentials against Firebase on protected requests. Provider
revocation/password changes deny those sessions; requesting recovery alone does
not. The first otherwise valid password login may require following a provider
verification email before retrying. Lab codes and researcher email sessions remain
independent; neither grants administrator access. The private service README owns
provider configuration, private password hand-off and free-plan limits. Actual live
provider readiness is recorded in the
[account portal plan](exec-plans/active/fpvs-account-portal.md).

Cloudflare checks the current lab permission and proxies the allowlisted private
GitHub asset. A direct private repository link would require GitHub access. After
downloading a `.fpvsbundle`, drag it onto Studio's **Welcome screen** and follow the
ordinary bundle review/setup flow. The website supports discovery, citations and
delivery; Studio owns project setup, update review and execution. Browser downloads
are ordinary imports and do not create the native Library origin receipt. To enable
project-version checks for that local copy, link it explicitly in the version dialog.

The browser connection lasts seven days and has its own revocable credential,
separate from Studio enrollment and email sign-in. The owner roster identifies it
as **Website browser**. Disconnect revokes only that browser credential; replacing
or revoking its lab code disables all credentials linked to that code. Website
experiment content remains protected even though its page shell is public.

The OpenFPVS Administrator manages website descriptions and publication links
at `/admin`, selecting the exact experiment and version before saving. Claims and
recorded download counts are keyed to experiment ID, version and bundle SHA-256;
new versions do not inherit papers from previous releases. Publishing bundles
remains the existing Studio maintainer workflow. The website has separate browser
APIs for enriched metadata; the strict native `/v2` catalog remains separate.
Reader pages omit stimulus-set labels, category filters/tags and artifact details;
the administrator editor manages descriptions and publications. Native Studio
category metadata and bundle validation remain unchanged. The service retains the
historical `stimulus_set` database column dormant without a migration.

Reader pages show **x total downloads** per experiment. The server aggregates all
recorded versions/digests for that item ID, including retired or unavailable
artifacts, so experiment totals remain stable when a version is withdrawn.
The technical counter records authorized download starts through Studio or the
website after valid upstream asset retrieval and the final access check. Repeated
requests count. Denied, revoked and unavailable requests do not; a later transfer
failure or cancellation may still count. Tracking begins with the website migration
and does not reconstruct historical usage. Browser `website.total_downloads` is the
experiment total; compatible `downloads_started` and `tracking_since` fields remain
for exact-artifact technical metadata. Counter explanations are kept in developer
documentation rather than repeated in the reader UI. Counts do not
measure completed transfers, unique researchers or successful local save/import.
Current deployment acceptance is recorded in the
[account portal plan](exec-plans/active/fpvs-account-portal.md).

## Project version checks

Opening a linked project checks the Library in an app-owned worker, then rechecks
every five minutes while that project is open and idle. A newer compatible published
version eligible for download opens the nonmodal update-review dialog once per project and
release during a Studio session. The offer waits until presentation, modal dialogs
and other active windows finish, and Studio is in the foreground. **Remind me later**
closes the review and allows the same release to be offered at the next eligible
automatic check after 30 minutes in the current Studio session. Closing the window
normally dismisses that offer for the session. A later release can be offered
independently. Polling waits while review or download work is open. Installation
requires an explicit action.
The Home notice, **Review update...** and **File > Project > Update Project Version...** retain
manual access. Offline, revoked
or unavailable service states do not block project opening or claim the project is current.

The dialog shows the installed and Library versions, the release description and minimum
Studio version. **Update current project** is the primary action for a known,
linked older version. **Download separately** remains secondary. A reminder leaves
the automatic-check preference in place and manual review available from Home or File.
View-only access and incompatible Studio versions keep details visible but disable
installation. Unknown installed versions require explicit version review before
updating in place; a separate download remains available when eligible.

A current-project update replaces authored experiment settings, conditions, tasks
and stimuli in the same folder. It preserves the local project ID/name, participant
electrode exclusions, repeat-visit policy, runs, logs, private reporting/recovery
records and unrelated root files. Local recording hardware, trigger transport and
physical monitor calibration are retained; authored background, geometry, timing
and event codes come from the new version. Both the original bundle and the locally
configured result pass canonical validation/compilation before commit.

The previous project.json, complete stimuli tree and Library receipt are retained
under `<Studio Root>/.fpvs-studio/project-backups/<local-project-id>/<UTC-UUID>/`.
RESTORE.txt describes recovery. Unknown files inside the old stimuli tree stay in
that backup rather than being merged into new stimulus pools. Existing participant
outputs stay in the active project and are not moved into the authored backup.
Save/Discard/Cancel runs before transfer; cancellation before commit leaves the
project unchanged. Failed file moves roll back. A late cancel cannot turn a
successful commit into a failure. An incomplete rollback or failed GUI adoption
locks editing/saving until the operator closes and reopens/restores the project.

`core/project_bundle_update.py` owns snapshot hashing, strict staged validation,
local-field preservation, backup and rollback. The worker rechecks authored bytes
and the origin immediately before commit. Close other Studio instances using this
project before updating; these checks do not introduce a project-wide runtime lease.
The nonmodal review retains the collection-change warning and provides full-value
preservation/backup guidance. Editor drafts from the old version are discarded only
after a successful commit, before the updated document is unlocked.

The runtime recovery owner also checks before transfer/commit. Active or uncertain
execution lifetimes and unreviewed recoverable interruptions block replacement;
resolve them first or download separately. Reviewed history remains available.
Restore the prior authored backup before using an old original-plan rerun, since
the current version's stimulus files may differ from that plan.

`data_sharing/project_updates.py` checks all saved report scopes and capture intents
before transfer and again before commit. Pending, held or failed reports and
unfinished captures block in-place replacement, including when sharing is off.
Resolve them in Data Sharing & Comparison, or download separately to keep that
version and its queued reports. Old reports/profiles/credentials are never relabeled.
A saved Results connection may need reconnecting for the new version; review warns
about that consequence. See [Data sharing](DATA_SHARING.md#library-project-updates).

Separate downloads keep the existing verified transfer, bundle review, display
review and collision-safe new-folder workflow. If the selected release or a newer
one is already installed elsewhere, only another separate download is disabled;
an older current project may still be updated. Other installed copies are untouched.
Unlinked projects show explicit linking fields; empty details/status rows remain
hidden. The Library browser retains descriptions, restrictions, installation state
and recoverable errors.

Both download choices replace the review with a progress view using the Studio
updater rail in `gui/update_progress.py`. The percentage reflects bundle bytes.
In-place updates show file verification and apply as separate stages with an
indeterminate rail. The rail respects the system motion preference.

New Library imports atomically include `.fpvs-library/project-origin.json`, storing
the service origin, stable item identity, installed version, verified bundle SHA-256,
local project ID and automatic-check preference. `core/library_origin.py` owns this
bounded local receipt; `core/project_bundle.py` writes it before the import commit.
`core/library_installations.py` owns read-only installed-project discovery and version
decisions; `library/installations.py` applies those decisions before payload transfer.
It contains no credentials and is excluded from ordinary bundles and clean publication.
Moving the entire local project retains it; exporting/importing a general bundle does not.

Earlier downloads and manually created projects have no trustworthy Library identity.
This also applies to ordinary imports of bundles downloaded through the website.
Use the version dialog to link one explicitly; enter its installed version only when
known, otherwise leave it unknown. Studio never guesses from a title or folder name.
**Change library link...** can correct an association. **Check automatically**
controls both on-open and periodic automatic checks. **Check again** still
works when automatic checks are off. New unrelated experiments and unpublished review
uploads are not updates to a linked project.

`library/project_updates.py` compares semantic versions by item identity, so removal of
the installed release does not prevent discovery of a newer one. Changed bytes under the
same version and ambiguous equivalent versions are reported explicitly. The saved
service origin cannot redirect credentials or requests away from the configured client.
`gui/project_update_controller.py` owns jobs, cancellation, stale-window suppression,
automatic offers, notices and explicit import handoff. The dialog minimum/default is
`640x470` / `700x500`. Home notice acceptance includes `760x520` and `1120x720`
with long content.

## Service and access boundary

### Account portal

The private `zcm58/OpenFPVS-Website` repository owns the website and account portal
at `https://openfpvs.com`, with protected `/admin` content and management APIs restricted
to the OpenFPVS Administrator. Registration/sign-in remains available at `/sign-in`; lab-code
browsing uses `/` or `/library` and does not require an email session.
The initial configured owner is `zackmurphy25@protonmail.com`. Changing that identity
requires updating the backend owner setting; it
does not move user accounts or experiment files. Current deployment/acceptance status
is recorded in the [account portal plan](exec-plans/active/fpvs-account-portal.md).

The move to `openfpvs.com` retains the same Worker, D1 database, accounts, lab
codes and grants. Browser authentication uses host-only cookies, so researchers
and administrators sign in again on the new hostname. Native Studio retains the
service origin documented below, preserving enrollment and project-origin receipts.
The migration uses free services only; the personal website, Feedback service and
separate Results service remain independent.

The owner can create one reusable code per lab with view or download permission.
Enter a chosen code or leave the optional field blank for a secure generated code.
Custom codes are case sensitive and accept 12–128 printable ASCII characters,
without spaces at the start or end. The same field chooses a new code when
replacing an existing one; previously used codes cannot be reused. Invalid or
unavailable replacements leave current access intact.
The PI/lab manager distributes it to that lab's PCs; each receives its own protected
device credential without researcher registration or email. Plaintext is shown only
at creation. Replace a lost code or revoke it in the dashboard: both permanently
revoke enrolled tokens under the old code. The dashboard lists each code's lab PCs
and can revoke an individual PC. Code holders cannot administer access or upload
experiments/results. Sharing a code grants the selected Library permission, so it
should be distributed only within the approved lab.

Each PC enrollment has its own name, enrollment/revocation timestamps and a
last-seen timestamp updated at most hourly. Individual revocation disables that
credential, not a physical hardware identity. Someone who still holds the shared
code can create a fresh enrollment; exclude them by replacing the code and keeping
the replacement within the remaining approved operators.

Existing individual account access remains available: researchers verify their
email, supply name/institution/requested lab and await
manual review. Email verification never grants Library access. The owner creates/assigns labs, approves view or download grants and manages
linked computers. An approved user or the owner can issue a short-lived computer
invitation; the server stores only its hash. Studio's existing enrollment request
redeems it into the normal native credential. A grant is checked on every protected
request; revoking it disables its invitations and enrolled computers. View grants
allow catalog browsing; download grants also allow experiment bundle transfer.
Each assigned lab accesses the existing shared catalog in this first version; lab
assignment does not yet select separate experiment inventories.

The native service hostname remains directly available for released Studio clients
and saved project-origin receipts; native requests cannot follow a portal redirect.
Existing legacy reusable-code enrollments have no verified human
identity or lab grant; the owner dashboard lists them explicitly as unlinked devices
and can revoke them individually. They are not silently assigned to new accounts.
Downloaded experiments remain independent local copies. Library approval does not
opt a project into data sharing or authorize uploads to the separate Results service.

The private repository owns web source, D1 migrations, verification and deployment;
the personal site's main address remains served by its existing repository. Email
delivery and the configured owner email are service prerequisites, not desktop settings.
The portal uses Cloudflare Workers/D1 and Resend Free only. Sending stops at the
application's UTC limits of 100 emails daily and 3,000 monthly; paid overages and
automatic account approvals are excluded. Administrator API requests require a
verified session for the configured owner, with CSRF protection for mutations.

Private GitHub Releases in
[`zcm58/OpenFPVS-Website`](https://github.com/zcm58/OpenFPVS-Website)
hold versioned bundles. That repository owns the Cloudflare service, invitation/device
administration, catalog publishing and deployment. GitHub App credentials stay on the
service; desktop clients receive only authorized catalog metadata and streamed bytes.
See its operational README for live service configuration and maintainer commands.

The native service origin is `https://openfpvs.com`, exposed by `library/client.py`
as `DEFAULT_LIBRARY_SERVICE_URL`. It is not a GUI preference or a project setting.
The public website is maintained separately in the sibling `../OpenFPVS` repository.
`LibraryClient(service_url=...)` remains the explicit constructor seam for isolated
deployments and tests; unrelated custom origins are preserved.

The two previous managed origins,
`https://fpvs-studio-library.fpvs-studio-zcm58.workers.dev` and
`https://fpvs.zack-murphy.com`, now select the canonical native origin. Reconnect once
with the existing lab code: credentials and caches are scoped to the new origin,
and old device tokens are never copied or reused. The existing startup connection
prompt appears until that enrollment succeeds; Continue offline preserves local use.
Native routes remain `/v2` with schema `1.0`, and redirects remain unsupported.

Core's `library_origin.py` owns this exact managed-origin policy. Project-version
checks and duplicate-install decisions recognize these prior origins as the same
Library without rewriting installed receipt files or contacting their saved host.
Other origins remain distinct and require an explicit Library link correction.

The September 17, 2026 deployment at the previous workers.dev origin was verified using
two independent credentials on one Windows computer: enrollment, native credential
reload, both catalog entries/downloads, import, revocation, and local reopen/compile
after disconnect. These checks do not substitute for visible or second-machine tests.

The private release `library-test-v1` contains **Library Demo - Words** and
**Library Demo - Cognitive Load**. The user-provided reusable enrollment code is a
temporary test configuration held only as a server secret hash. Each enrollment still
receives its own revocable credential. The Library is included in ordinary releases;
install at least the Studio version shown for the selected bundle. MSMS AB 1.1.2 requires Studio 2.2.4.

The current client contract uses schema version `1.0`:

| Request | Contract |
| --- | --- |
| `POST /v2/enroll` | JSON `schema_version`, `code`, `device_token`, `device_name`; response `schema_version`, `device_id`, `library_name`. |
| `GET /v2/catalog?kind=experiment` | Device bearer credential; response `schema_version`, `library_name`, `items`. |
| `GET /v2/items/{item_id}/versions/{version}/download` | Device bearer credential; exact selected item/version bytes. |
| `DELETE /v2/device` | Device bearer credential; revoke this enrollment and return JSON. |

Native `/v2` retains JSON `schema_version: "1.0"`; the route version changes
enrollment compatibility, not project or bundle formats. Previous native `/v1`
requests return HTTP 426 `client_upgrade_required`, including enrollment. Computers
must update Studio and reconnect using their currently valid lab code. Old machine
credentials are revoked server-side; startup discards their previous-protocol local
credentials under the existing cache lock and offers connection or **Continue offline**.
The new enrollment always uses a fresh random token. Current `/v2` pending tokens remain
retryable after a lost response. Existing local projects continue to work offline.

Clients send `X-FPVS-Library-Metadata: 1` for enrollment/catalog requests;
responses additionally include `access_level` (`view` or `download`) and nullable
`lab_name`. The client continues to validate the bounded native metadata contract.
Catalog refresh updates locally stored permission metadata. A download-only denial
does not erase a valid view-only enrollment; revoked/invalid device access does.

Each catalog item contains `item_id`, `kind: experiment`, `version`, `title`,
`description`, `experiment_category`, `filename`, `size_bytes`,
`uncompressed_size_bytes`, `file_count`, `sha256`, and `min_studio_version`.
Unknown metadata fields, unsupported schemas, duplicate identities, invalid filenames,
unsupported categories and malformed versions are rejected. Phase 1 requests only
experiments; service-side filtering preserves compatibility when Phase 2 adds conditions.
Website descriptions, publications and download totals are returned only by the
separate browser API and never added to this native contract.

Before enrollment, Studio generates a random device token and saves a pending credential
in the OS store. A lost response retries the same device identity instead of consuming a
new invitation. Windows uses Credential Manager through the native API. Linux explicitly
uses the Secret Service backend and requires an unlocked desktop keyring; unavailable
secure storage is an actionable error. There is no plaintext credential fallback in
QSettings, project files, logs, bundles or caches. Invitation lifetime, reuse limits and
revocation policy belong to the service, including any temporary test invitation.

The client rejects redirects and sends credentials only to the configured HTTPS origin.
Catalog parsing is limited to 1 MiB and 500 items; each archive must be smaller than
2 GiB, declare no more than 20 GiB extracted content and 50,000 files. The catalog's
minimum Studio version gates downloading. Current network bounds are a 10-second socket
timeout, a 30-second metadata deadline and a 30-minute transfer deadline. Reads and
hashing are chunked and cooperatively cancelable; a blocked socket may take its timeout
to return. Size and SHA-256 must match before import. Core still applies its independent
archive/member/manifest/compile validation; network metadata cannot bypass it.
Truncated transfers report the received and expected byte counts; checksum failures
ask the user to refresh the catalog. Partial downloads are removed rather than imported.
The service uses the Workers native fixed-length stream to advertise and enforce
the payload size without a JavaScript loop over large downloads. Download-start
counting occurs before the response, without inspecting payload chunks.
The October 2 service
fix verified the complete 502,495,471-byte Cognitive Decline bundle after repeated
truncation near 100 MB, plus a fresh MSMS AB 1.1.2 download. Both imported and compiled
offline at fresh short and long Windows roots on one PC.

## Ownership and local storage

| Owner | Responsibility |
| --- | --- |
| `library/models.py`, `errors.py` | Bounded catalog/enrollment contracts and safe user-facing errors. |
| `library/client.py` | Enrollment, authorized requests, timeouts and verified transfer. |
| `library/credentials.py` | Windows Credential Manager and Linux Secret Service adapters. |
| `library/cache.py` | Private per-user cache, no-follow checks and cross-process lease. |
| `core/project_bundle.py` | Whole-project archive validation, strict Library inventory, bounded JSON, staged validation, cancellation and pre-parse/pre-compilation resource guards; see [Security](SECURITY.md#upload-and-download-trust-boundaries). |
| `core/participant_portability.py` | Participant font requirements, approved paths and independent font and license digests. |
| `core/project_bundle_update.py` | Explicit same-folder replacement, snapshot checks, local-data preservation, backup and rollback. |
| `data_sharing/project_updates.py` | Read-only Results readiness before replacement; no report or connection relabeling. |
| `runtime/condition_recovery.py` | Read-only lifetime and interruption readiness before replacement; recovery evidence stays intact. |
| `core/compiler_limits.py` | Pre-allocation bundle compilation budgets. |
| `preprocessing/inspection.py` | Actual image format, structure and bounded pixel decoding. |
| `core/library_publish.py` | Explicit clean publishing preparation without modifying source projects. |
| `gui/library_dialog.py`, `library_controller.py` | View state and orchestration through app-owned `update_lifecycle.py` jobs. |
| `gui/controller.py` | Existing root/review/display/document handoff and cancellable Library import. |
| `gui/library_access_dialog.py` | Optional startup lab setup and app-owned local credential/enrollment jobs. |

On Windows, downloads live under
`%LOCALAPPDATA%/FPVS Studio/experiment-library/<origin-hash>/`.
Linux uses `$XDG_CACHE_HOME/fpvs-studio/experiment-library/<origin-hash>/`, or
`~/.cache/fpvs-studio/experiment-library/<origin-hash>/` when XDG is unset.
Cache permissions restrict access to the owning user; Windows permits SYSTEM as well.
Cache paths reject links, reparse points and unsafe files. Cleanup removes only
recognized Library files. The bounded cache retains at most one verified payload plus
one partial during an operation; cached payloads left by an interrupted process or
failed cleanup are rehashed and reauthorized before reuse.

`download()` returns a verified `Path` with an interprocess cache lease. The caller must
invoke `release_download()` after review rejection, failure, cancellation or import
completion, not merely when network transfer ends. The Library controller holds that
lease while the existing importer reads the archive, preventing another Studio process
from replacing the payload. Release removes recognized downloaded archives and partials
before unlocking, including after rejected review, canceled setup or import failure.
The small lock file stays in place for cross-process coordination; unrelated files are
never removed. Cleanup failures are logged without changing an already committed import
or masking a transfer error, and the next download retries cleanup. Core removes its
extraction staging directory when import finishes. The imported project refers only to
its own copied files.
No updater staging directory, installed program file or downloaded script participates.

## Local payload validation

Library preparation, publication verification, and Library-origin imports use the same
backend validation. The upload/download screens, review steps and progress stages are
unchanged. Publication revalidates the actual bundle before acquiring publishing
credentials or contacting GitHub; a matching preparation report or checksum is not
proof that its contents are safe.

Before extraction, Library payloads must contain `project.json` and
`stimuli/manifest.json`. Allowed assets are PNG/JPEG images declared by the manifest,
task/modifier references or authored source/variant directories, and the optional
[Open Sans files](#participant-fonts-in-project-bundles). Folder-based projects with
incomplete manifest inventories remain supported. Scripts, executables, shortcuts
and unrelated payloads are rejected. All bundles reject links, special files and
encrypted members. Studio accepts stored or deflated ZIP entries and checks paths,
case collisions, sizes, counts, compression ratios and checksums. Ordinary archives
can also retain research records such as original word-list files.

Validation limits are deliberately above current presets and expected 256–1024-pixel
images. Limits fail explicitly; content is never truncated or rewritten.

| Resource | Limit |
| --- | --- |
| `project.json` / `stimuli/manifest.json` | 8 MiB / 16 MiB effective archive limits, bounded before parsing |
| Encoded image | 64 MiB per file |
| Approved participant font and license | 256 KiB per file, exact SHA-256 required |
| Image dimensions / pixel count | 8,192 per axis / 16,777,216 pixels |
| Estimated decoded pixel buffer | 64 MiB per image (four bytes per pixel) |
| Session entries and block repetitions | 10,000 each |
| Weighted events per run / session | 100,000 / 500,000 |
| Task content × repeats × retry attempts | 1,000,000 work units |
| Scheduling search and repeated pool scans | 10,000,000 work units per compilation |
| Total stream and lead-in frames | 20,736,000 (24 hours at 240 Hz) |

The image owner restricts decoders, checks extension against actual format, verifies
structure, and fully decodes pixels before project commit. Animated/multipage,
truncated, corrupt and oversized images fail. Ordinary archives additionally support
BMP/TIFF source provenance. Exact image bytes are preserved. Compilation budgets use
conservative counts including markers, fixation candidates, masking decorations/catches,
and bound task expansion before schedules are built. Cancellation is checked between
image phases and throughout compilation. Recursive scheduling searches also consume a
per-invocation work budget; unchanged seeded fixtures verify normal behavior.

These checks reduce unexpected-content and resource-exhaustion risks. They are not
malware scanning or process isolation: decoder overhead is additional, and a running
Pillow C decode cannot be interrupted until it returns. Release authenticity still
depends on the configured service/GitHub access; signed catalogs are separate work.

### Participant fonts in project bundles

Both ordinary and Library bundles retain the applied `participant_style` and
task-step `screen_designs` in `project.json`. These fields refer to fonts by family
name. See [moving participant screens](PROJECT_CONFIG.md#moving-participant-screens-between-computers)
for the export and import steps.

The `fpvs_bundle.json` schema stays at `1.0.0`. When a project default, task,
screen or element references Open Sans, the exporter adds the optional field
`"participant_fonts": "open-sans-v1"` and two entries in the existing `files`
inventory.

| Project-relative path | Contents |
| --- | --- |
| `stimuli/participant-fonts/v1/OpenSans-Regular.ttf` | Studio's approved Open Sans font |
| `stimuli/participant-fonts/v1/OpenSans-OFL.txt` | SIL Open Font License with LF line endings |

Studio validates both declared hashes against the values pinned in
`core/participant_portability.py` and checks the extracted bytes before installing
the project. Recomputing the archive's hashes cannot authorize replacement files.
Unknown font versions, incomplete pairs and unused font payloads fail validation.
Older bundles that omit both the declaration and the files can use Studio's
shipped Open Sans. Arial uses the installed Windows copy. Export leaves the
source project unchanged and omits the pair when Open Sans is no longer referenced.

## Developer publishing in Studio

Developer tools ship in both source and installed builds and default to disabled.
Open **Settings > Advanced**, select **Enable developer mode**, enter `developer`,
and select **Enable**. Close and reopen FPVS Studio before the publishing action
appears under **File > Export**. Disabling also requires a restart. The Advanced page
shows the saved preference and whether a restart is pending; incorrect passwords or
canceling an unlock never enable it. No automatic restart interrupts unsaved work.

`developer/enabled` is a per-user app preference in the existing QSettings store. The
controller captures it once at startup, so project switches cannot activate a pending
change. It persists through normal updates without becoming project/bundle data.
No developer launcher, source checkout, external publisher script, or Python install
is needed by the packaged GUI. The old environment-variable opt-in is no longer used.

The requested password is a convenience gate, not GitHub authorization. Before uploading,
the bundled publisher verifies GitHub user `zcm58`, the fixed private repository,
and write permission. It obtains a credential from the maintainer's existing
noninteractive Git credential helper (Git must be installed and signed in on a publishing
machine), or an explicitly configured `GH_TOKEN`. No GitHub credential is bundled,
saved in settings, collected by the developer-password field or written into projects.
The download service's read-only App and researcher invitation/device credentials
cannot publish. A different account knowing the developer password gains the interface,
not repository write permission.

1. Open the experiment and select **Publish to Experiment Library...**. Wait for the
   account check, then enter its Library title, stable study ID, version, description
   and minimum Studio version.
2. Prepare the bundle. Pending editor changes must save successfully first. Preparation
   copies through the existing clean publishing exporter, without uploading. Review the
   file counts, archive size, checksum, included/excluded paths and sanitized settings.
3. Select **Publish** after reviewing that exact bundle. The worker uploads/verifies
   its immutable Release asset, then commits the merged `catalog.json` directly to
   GitHub `main`. No manual metadata editing, Git commit or push is needed in this flow.
4. Success is shown only after catalog publication is confirmed. Researchers can then
   refresh the Library. A newer publication never changes an already installed copy.

Keep the same study ID and increase the version for a revised experiment. Fields lock
after preparation so Publish cannot send different metadata from the reviewed bundle.

New publications with bound image/text choice grids, choice/rating questions or
editable-text questions require a declared minimum of Studio **2.5.7** or later.
Native mouse-press capture first shipped in 2.5.0; 2.5.7 also retains clicks during
first-flip keyboard clearing and aligns text hit-testing with visible labels.
Clean preparation and final prepared-bundle verification reject a lower declaration,
including manually edited reports. This floor applies to both before and after tasks;
unused modules do not raise it. Other features may require a
newer minimum. This guard changes no task content, selection rules or timing, and
cannot update an already installed application or change a previously published release.

Failed publications retain their prepared files and can retry the same payload.
Cancellation checks run between requests and during hashing/upload reads. An active
network request may take its timeout (30 seconds, or 120 seconds for uploads) to return;
credential lookup has a 30-second timeout. App shutdown waits for the worker.
Stopping an upload does not guarantee GitHub rolled back requests already received;
Studio reports an uncertain outcome and preserves the bundle for recovery. Reopen the
publisher to retry an in-session prepared publication. Do not regenerate different
bytes under an already used version or release tag.

An interrupted GitHub upload can leave an incomplete `starter` asset without a
checksum. Retry can recover this placeholder after its last update is at least five
minutes old: Studio rehashes the retained bundle, rechecks the release and asset,
removes only the matching uncatalogued placeholder on an unpublished draft, and
uploads the same bytes. Recent uploads, published releases, catalogued assets, and
completed assets with missing or mismatched hashes are never replaced automatically.
The replacement must pass the normal size/SHA-256 checks before release or catalog
publication. See [GitHub's failed-upload behavior](https://docs.github.com/en/rest/releases/assets#upload-a-release-asset).

The bundled publisher fetches the current online catalog, merges existing experiments, and updates
it using GitHub's file SHA. A concurrent change causes a bounded refetch/merge retry;
conflicting changes to the same published version are refused. GUI publication does
not modify the service checkout's working files. Run `git pull --ff-only origin main`
there before subsequent manual repository work. The Contents API requires repository
write access and the current file SHA for replacement; see
[GitHub's Contents API](https://docs.github.com/en/rest/repos/contents?apiVersion=2026-03-10#create-or-update-file-contents).

## Preparing complete projects for publication from the command line

Use the explicit preparation tool rather than uploading an ordinary export without
review. It accepts a saved project directory or existing `.fpvsbundle`, creates a staged
copy, validates the clean export by importing it, and reports SHA-256 and inventory.
The source remains unchanged; existing outputs are never overwritten.

```powershell
# Run from the FPVS Studio source checkout. Replace the source and study values.
$studioRepo = (Get-Location).Path
$python = Join-Path $studioRepo '.venv3.11\Scripts\python.exe'
$sourceProject = 'X:\Studies\Example'
$itemId = 'example-study'
$version = '1.0.0'
$tag = "$itemId-v$version"
$bundleDir = Join-Path $studioRepo "build\library-publications\$itemId-$version"
$bundle = Join-Path $bundleDir "$itemId-$version.fpvsbundle"
$metadata = Join-Path $bundleDir "$itemId-$version.json"

& $python scripts\prepare_library_bundle.py $sourceProject $bundle --dry-run
if ($LASTEXITCODE -ne 0) { throw 'Bundle review failed.' }

# Review the inventory above before creating the publication files.
& $python scripts\prepare_library_bundle.py $sourceProject $bundle --metadata $metadata
if ($LASTEXITCODE -ne 0) { throw 'Bundle preparation failed.' }
```

`--minimum-studio-version X.Y.Z` overrides the current Studio version in review metadata.
`--dry-run` still compiles, imports and hashes a temporary bundle, then removes it; it
does not write the output bundle. The destination's parent may be created, and an
explicit `--metadata` path writes the review JSON even with `--dry-run`.
Use a new output directory for each publication. Do not save dry-run JSON there: the
publisher reads every `*.json` in the selected directory and rejects dry-run reports.

Preparation includes referenced stimulus sets, original and declared derived images,
authored word lists, task media and the complete project's tasks/modifiers.
Modifier-owned base, target, mask, backdrop and fixation images use the same contained
asset ownership as ordinary bundle exports. A canonical
`stimuli/manifest.json` is still required, including an empty one for native-only projects.
The exporter omits unrelated media and files outside the declared asset closure, including logs, runs,
caches, receipt folders and credentials. It clears participant electrode selections,
the source monitor name and app-local condition-profile identity. Every Library
bundle sets `settings.triggers.serial_port` to `COM3`, including preparation from an
existing bundle. Serial-port editing in the GUI is deferred; the source project or
archive remains unchanged.
Untyped derivative provenance containing credential keys or machine-local paths is
rejected. Review authored instructions, descriptions and images before publishing a real
study: automatic field sanitation cannot determine whether free text or pixels identify
a participant. The review JSON lists included/excluded paths and sanitized fields; keep
that local inventory out of the public-facing catalog.

Generate two artificial transfer fixtures without reading real studies:

```powershell
.\.venv3.11\Scripts\python scripts/create_library_test_bundles.py "build\library-test-bundles"
```

This produces a word-stream project and a Cognitive Load project with geometric
placeholders and backward-counting tasks, plus JSON review metadata. They test transfer
and setup, not a validated research protocol. Both preparation tools only write local
files. Upload and catalog publication are separate maintainer operations in the private
Library service repository.

### Uploading and making an experiment visible

For command-line publishing, use the Studio Python environment; the private repository
script delegates to `fpvs_studio.developer.catalog_publisher`. The GUI does not need
this checkout. The maintainer needs write access to the private
[`OpenFPVS Website` repository](https://github.com/zcm58/OpenFPVS-Website).
On this development computer its checkout is `build/experiment-library-service` inside
the Studio checkout. On another computer, clone that private repository and adjust
`$libraryRepo` below. The publisher uses `GH_TOKEN` or Git's configured credential helper;
the deployed service's read-only GitHub App key is not a publishing credential.

The preparation report already contains the title, category, minimum Studio version,
SHA-256, compressed size, counts and inventory. Add these four publishing fields while
preserving the generated values:

```powershell
$report = Get-Content -LiteralPath $metadata -Raw | ConvertFrom-Json
$report | Add-Member -NotePropertyMembers @{
    item_id = $itemId
    version = $version
    asset_name = Split-Path $bundle -Leaf
    summary = 'Describe the experiment, included stimuli, and setup the user should review.'
}
$report | ConvertTo-Json -Depth 20 |
    Set-Content -LiteralPath $metadata -Encoding UTF8
```

Use a stable lowercase, hyphenated `item_id` for one study. Use a new version, filename
and release tag when its content changes. Published item/version pairs are immutable.
The minimum Studio version defaults to the exporting checkout's version; preparation
enforces the mouse-task floor above but does not infer all other feature requirements.
Preparation reports may be up
to 16 MiB; the published catalog retains its separate 1 MiB bound.

In a clean Library checkout, update `main`, preview the release, then publish:

```powershell
$libraryRepo = Join-Path $studioRepo 'build\experiment-library-service'
Set-Location $libraryRepo
git switch main
if ($LASTEXITCODE -ne 0) { throw 'Switch the Library checkout to main before publishing.' }
git pull --ff-only origin main
if ($LASTEXITCODE -ne 0) { throw 'Update the Library checkout before publishing.' }

& $python scripts\publish-catalog.py --tag $tag --bundle-directory $bundleDir --dry-run
if ($LASTEXITCODE -ne 0) { throw 'Publication review failed.' }

& $python scripts\publish-catalog.py --tag $tag --bundle-directory $bundleDir
if ($LASTEXITCODE -ne 0) { throw 'Publishing failed; do not commit the catalog.' }

git diff -- catalog.json
git add -- catalog.json
git commit -m "Publish $itemId $version"
git push origin main
```

The publisher uploads a draft release, checks GitHub's asset digests and sizes, publishes
the release, and updates the local `catalog.json` while retaining existing experiments.
Review that diff before committing. Uploading an asset alone does not list it: users
see the experiment after the catalog reaches `main` and they refresh or reopen the
Library. All authorized devices see the same catalog. New machines enroll with the
lab's current invitation code; already enrolled machines keep their device credential.
Publishing compatible content requires no Worker redeployment or Studio update.
Previously downloaded projects remain independent copies and are not changed by later
publications.

## Local maintainer signing

This maintainer PC uses an unchanged trusted Ed25519 signing key protected for its
Windows account at `%LOCALAPPDATA%/OpenFPVS/signing/key.dpapi`. Do not copy a
DPAPI-protected file from another PC and expect it to unlock here. The Website's
canonical `scripts/sign-safety.mjs` supports an authenticated encrypted one-time
transfer to this PC's public transfer request, then re-protects the same key for
this account. The original key/public pin and existing approvals are preserved.
Private keys never enter plaintext files, Git, project bundles or public scanners.
See the private Website checkout's SIGNING_TOOLS.md for custody and migration.

The installed self-contained command uses the canonical validator/signer, refreshes
ClamAV definitions and verifies the result against the existing public pin:

```powershell
& "$env:LOCALAPPDATA/OpenFPVS/signing/tools/Sign-Experiment.ps1" `
    -Bundle <exact.fpvsbundle> -ItemJson <exact-catalog-item.json> -Proof <new-proof.json>
```

Use `-CheckOnly` to verify the local tools without opening the key or using the
network. The command changes no global profile/PATH/service settings. Exact item
metadata comes from the published catalog, not an unmodified preparation report.
The Website owns the tool source, installer, bounded subprocess/log handling and
source/integrity profile; GitHub and Cloudflare authorization stay in their OS stores.

A published GitHub asset remains withheld until its signed proof is registered.
Use the Website's canonical safety-registration-sql.mjs and existing authorized D1
operator, or its owner-session/CSRF API. Register within one hour of signing and
confirm the exact digest in the live catalog/provenance. Successful exact-artifact
admission remains valid until withdrawal; changed bytes need fresh validation.
Do not initialize or rotate a production key to work around missing local custody.

## Verification and visible acceptance

```powershell
./scripts/verify.ps1 -Scope library -Tier focused
./scripts/verify.ps1 -Scope project-io -Tier focused
./scripts/verify.ps1 -Scope gui -Tier focused
./scripts/verify.ps1 -Scope data-sharing -Tier focused
./scripts/verify.ps1 -Scope runtime -Tier focused
./scripts/verify.ps1 -CheckConfig
./scripts/verify.ps1 -Scope repo -Tier precommit
```

Windows archive tests may need a short explicit temporary root, for example
`PYTEST_ADDOPTS=--basetemp=build/t1`, when the host lacks long-path support.
This workaround is not proof that arbitrary long paths work. Bundle review, origin
hashing, collision checks, destination creation and Library cache I/O use the core
Windows namespace adapter. Bundle enumeration preserves the namespace on the directory
before traversal, so children exceeding the legacy limit remain visible even when
their parent directory is shorter. Regressions simulate Windows long-path policy being disabled
and transfer through long paths with spaces and Unicode, including receipt writing,
repeat imports and cache reuse; persisted study paths remain project-relative. Archive
validation also rejects file and folder spellings that differ only by case, preventing
Windows extraction from merging distinct source folders or replacing stimulus files.
Post-import regressions exercise the actual GUI worker read method without constructing
Qt objects, loading project/manifest JSON from long roots, retaining root/recent
preferences, rediscovering the project after restart, preserving root templates and
invalidating image-readiness scans after source changes. Display detection converts
Qt's logical screen geometry to physical resolution; the actual-size preview converts
physical stimulus dimensions back to logical drawing coordinates. Registered GUI
tests cover 100/125/150/200% scaling and root-folder selection. Visible acceptance is
still required before claiming a full GUI pass.
Backend tests cover credentials, enrollment retry, cache safety, bounds, corrupt transfers and publishing;
service tests run in their owning repository. Ordinary verification excludes Qt before
import. The registered `tests/gui/test_library_dialog.py` covers the view and lifecycle
with controlled clients/importers; it does not access the live service.

| Surface | Minimum | Default |
| --- | --- | --- |
| Experiment Library | 900×640 | 1040×760 |
| Project version review | 640×470 | 700×500 |
| Welcome with four project actions | 760×520 | 1120×720 |
| Create Project, all three pages | 760×500 | 800×500 |
| Developer publisher | 860×680 | 940×760 |
| Upload Project for Review | 760×600 | 820×660 |
| Settings with Library access | 700×604 | Minimum |
| Settings with local Test Mode | 700×694 | Minimum |
| Settings with AB Pilot Mode | 700×764 | Minimum |

In an approved visible session, check both themes, display scaling, long titles and
descriptions, empty/error/disconnected/busy states, keyboard navigation, and all controls
at these sizes. Exercise root-picker and Save cancellation, download Cancel/Close/Escape,
Already installed, Review update and Review existing project with long installed paths,
the collection warning and **Remind me later** / **Download separately**,
refresh after an external import, and an older project with the latest version already
installed beside it. Confirm all duplicate paths transfer no payload bytes. Exercise
extraction cancellation, late commit, app quit and a revoked credential. Existing local
bundle import/export remains available independently of the Library.
With a visible Home update notice, resize Studio from 760×520 to 1120×720 and back.
Verify **Review update...** fits and the full notice remains accessible.
For each project update download route, verify the transfer percentage, Cancel,
and the verification or review handoff. Check the in-place apply stage and restored
review after cancel. Repeat a transfer with reduced motion and verify the stage and
percentage remain readable. After **Remind me later**, confirm manual review still opens.

For a scripted live update check, run Studio's Qt application event loop and advance
on worker signals or timer callbacks. Repeated `QTest.qWait` polling can starve the
Python worker while it fingerprints the installed project, leaving the dialog on
**Preparing update** before the download request is sent. Start with a fresh copy
and an empty download cache, then reopen the updated copy from disk.

On a computer with no Library connection, open Experiment Library and search for
**FPVS Oddball Demo**. At 900 × 640 and 1040 × 760 in Light and Dark, check that the
**Experiment preview** guidance and both labeled strips fit. Confirm that the
fifth and tenth images are red or green in their respective conditions. Download
the demo and confirm its reviewed import. Connect a
view-only lab and confirm a lab project is view-only while the public demo still
offers its applicable download or installed action. Repeat with reduced motion
enabled and confirm the list and status remain legible without transitions.
Check **View > Experiment Library...**, both Create Project choices, and Back from
details to category to source choice. Confirm a Library selection does not create a
blank project and cancelling either path leaves existing projects unchanged.
In both source and installed builds, verify Advanced defaults off, wrong-password and
cancel handling, persistence across updates, and enable/disable requiring restart.
With developer mode active, check access denial, long descriptions/inventories, Prepare,
review, final Publish, immutable retry, cancellation and close/app quit while work is
active. Confirm normal launches and packaged builds omit the publishing surface. Tests
mock remote writes; a real new experiment is published only by an explicit Publish.

Release acceptance requires two separate machine/user profiles with different Studio
roots: enroll, list the same fixtures, install, inspect/edit Setup, disconnect networking,
reopen and compile, then test revocation on a fresh request. Verify an installed build,
an unlocked Linux keyring when supported, and a representative large archive. Source
tests do not establish visible acceptance, cross-machine access, physical timing or EEG
trigger delivery. Record unperformed checks in the active plan before release.
