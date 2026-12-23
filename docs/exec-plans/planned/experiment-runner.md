# Experiment Runner

Status: Planned

## Goal

Provide an app-wide mode for acquisition workstations where research assistants
can open and run existing experiments. A study lead configures Studio and
prepares the experiments before enabling Runner.

## Operator workflow

1. In full Studio, a study lead enables Experiment Runner and sets or confirms
   the workstation's six-digit Studio passcode.
2. Runner opens to a project picker and launch screen. Operators can select an
   existing experiment and go through the usual participant, visit, recording,
   display readiness, launch, and supported interrupted-visit workflows.
3. **Exit Experiment Runner** asks for the Studio passcode. Canceling or entering
   an incorrect passcode keeps Runner active. The mode persists across project
   switches and Studio restarts.

## Boundaries

- Block entry to project Setup and Studio Settings while Runner is active.
  Apply the gate to menus, shortcuts, the action palette, and alternate entry
  points as well as the Runner screen.
- Limit project selection to existing experiments. Keep authoring actions such
  as creating, importing, and modifying studies in full Studio.
- Keep the Studio passcode separate from an experiment's setup passcode. Exiting
  Runner restores access to full Studio. A locked experiment still requires
  its own passcode to enter Setup.
- Preserve the existing launch checks and acquisition writes, including visit
  records, recordings, and restart evidence. Keep configuration changes behind
  full Studio while allowing the choices already made as part of a visit.

## Decisions before implementation

- Choose where a study lead enables Runner, changes the Studio passcode, and
  recovers access if that passcode is forgotten.
- Decide how the project picker finds eligible studies, including projects that
  need Setup completed before launch.
- Confirm which visit-specific device choices operators need on a shared
  acquisition workstation.

## Acceptance

- Open and run an existing experiment in Runner, complete a visit, and recover
  a supported interrupted visit. Compare resulting records with full Studio.
- Verify Setup and Settings remain gated across navigation routes, project
  switches, and restarts. Check canceled, incorrect, and correct passcode entry.
- Confirm that leaving Runner preserves the experiment's own lock and the
  existing Studio preferences.
