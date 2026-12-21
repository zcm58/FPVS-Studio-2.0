# Update FPVS Studio

FPVS Studio can check GitHub Releases for newer Windows installers.

## In-App Update Check

Open **Help > Check for Updates**. If an update is available for your
Windows installation, save your work and choose **Update Now** in Studio
3.2.2 or later. In Studio 3.2.1 and earlier, look for **Download and Install**.
Studio verifies the download before closing to apply it.

In 3.2.2 or later, **Remind Me Later** pauses prompts for that version for
24 hours, even if you restart Studio. You can still open the update from
Welcome or Help. A newer release can prompt sooner.

## Startup Checks

Studio checks for updates when Welcome opens. In version 3.2.2 and later,
it checks again every 24 hours while open. Automatic checks and prompts
wait until participant sessions finish. Installation always requires your
approval.

If you use **FPVS Studio Preview**, install the next Preview separately.
Preview skips stable update checks.

## Manual Update

You can also download the latest installer from the
[GitHub Releases page](https://github.com/zcm58/FPVS-Studio-2.0/releases/latest).

Run the new installer over the existing installation. Your projects, templates,
run history, and logs are stored outside the install folder and should remain in
place.

## Projects With Repeat Participant Sessions

Repeat participant sessions are available in FPVS Studio **1.5.3 and later**.
Update any computer that shares a project and still runs a version earlier than
1.5.3. Existing projects keep repeat sessions disabled until you enable
**Setup > Project > Allow repeat participant sessions** and save.

See [Returning Participants](run-session.md#returning-participants) for the launch
confirmation, separate session folders, and numbered CSV/Excel summaries.

## If the Check Fails

In Studio 3.2.2 or later, open **Settings > Diagnostics** to see the last
successful check and any current error. Studio retries after 5 minutes, then
30 minutes, then every 2 hours. You can also choose **Check for Updates**
at any time outside a session.

If you use an older version, check again from Help. If GitHub is blocked on
your lab network, contact your IT team.
