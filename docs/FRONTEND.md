# Frontend

FPVS Studio's frontend is the Windows-focused PySide6 GUI. There is no web frontend in
the active app. Use the [shared OpenFPVS desktop guidance](DESIGN.md#shared-openfpvs-desktop-experience)
when choosing visual and interaction patterns.

## Public GUI Surface

- Image Equalizer is a project-independent dialog opened from the project Tools menu.
  Its folder table, automatic batch action and state/size contracts live in the
  [feature specification](product-specs/image-equalizer.md).
- Start GUI work from `../src/fpvs_studio/gui/AGENTS.md`.
- Use `../src/fpvs_studio/gui/components.py` for shared widgets, button roles, labels,
  status badges, and theme helpers.
- Use `../src/fpvs_studio/gui/design_system.py` for tokens and tiny text helpers.
- Keep detailed behavior and test guidance in `GUI_WORKFLOW.md`.

## Participant screen components

In the experimental Python 3.11 source build, **Edit appearance…** opens the
[screen designer](#visual-designer). Its interactive preview and the
[component demo](../scripts/participant_probe/README.md#try-the-phase-2-components)
use `gui.participant_screen.ScreenView`. On Windows, live task pages subclass
that same view. [The presenter](ENGINE_INTERFACE.md#windows-studio-participant-pages)
gates input on the first active, visible frame. PsychoPy still owns timed streams,
frame-counted passive scene steps and fixation practice.

Setup uses PySide6 widgets for navigation, forms and existing validation.
`setup_navigation.py` owns the sidebar. Review embeds the native Qt timeline
in `review_flow.py` and `review_timeline.py`. `review_flow_model.py` projects
the authored sequence and order rules without compiling a session or loading
participant media. `review_flow_remove.py` stages scoped removal and protects
Undo against intervening project edits. Studio and system motion preferences
control the preview shuffle and insertion affordance. The Settings summary
grid is built on first selection.

`condition_modifier_dialog.py` hosts
`participant_sequence.py` and `sequence_preview.py`. Nested `WorkspaceDialog`
editors share a window and retain separate drafts. The stream overview loads
without Qt Quick. Activity settings are created on first selection and image
thumbnails load when needed. `participant_instructions.py` owns the ordinary
start text editor shared with Conditions. The shared Qt Quick board
renders the selected page on the sequence, question and layout surfaces.
**Test answers** checks response rules independently of layout preview.
Windows visits take a copy of saved overrides at launch. CLI and Mac sessions
continue to use PsychoPy's task renderer.

- `core.participant_screen.Screen` version 1 describes a reference canvas
  and ordered elements. Keep this model separate from `ProjectFile`, `RunSpec`
  and `SessionPlan`. IDs are unique. Element order determines keyboard traversal
  and the order of returned choices. Boxes must stay inside the canvas without
  overlap, except for decorative panels behind the content. A screen has one
  submit control, optional text inputs, at most one
  choice group and one independent rating group. It may include a feedback
  region for exceeding the choice limit. Exact recognition grids can conceal
  eligibility so a distractor looks and focuses like a target. The form still
  excludes ineligible choices from the answer. Ordinary disabled questions,
  ratings and submit buttons retain their normal disabled state.
- Resolve a style from role defaults, screen properties and element overrides,
  in that order. Support family, pixel size, bold text, line height, alignment,
  text and fill colors, accent, corner radius and padding. Boxes set spacing.
  Use installed families or bundled Open Sans. The editable document supplies
  plain text and image keys only. Callers provide decoded `QImage` instances
  for those keys. No project URLs, QML, scripts or path resolution reach the
  view. Treat alternative text as participant-facing content.
- Construct the view on the GUI thread at the intended logical `QSize` before
  accepting responses. Uniform scaling centers the canvas within that size.
  Round both edges independently. Drawing and hit testing share Qt coordinates,
  including display scaling and margins. Recreate the view when changing target
  size. The view has a fixed viewport for the duration of a response.
- `ScreenFitError` rejects unavailable fonts or images, overflowing labels,
  insufficient editing space and unusable sizes before exposure. The source
  component requires at least 12 logical pixels for type and each displayed
  image dimension, 32 pixels per interactive side and 3:1 text contrast.
  A passive Masking fixation preview shows the original colored plus sign
  centered on its saved surround. This cue can have lower contrast than text.
  Instructions and live Qt pages always retain the 3:1 requirement.
  Controls reserve at least eight pixels around content for focus and selection.
  Check real layouts visually in addition to these minimums.
- `gui.participant_form.ParticipantForm` holds only transient answers.
  `submitted` emits one dictionary with `choices` (tuple of stable IDs),
  `rating` (ID or None) and `text` (enabled input IDs to untrimmed strings).
  Blank or whitespace-only required fields block submission. Escape and close
  emit `cancelled`. A completed page never emits another outcome. Keep task
  routing, scoring, clocks, records, asset containment and the stimulus stream
  outside this layer.

### Visual designer

Open the [disposable sample](../scripts/participant_probe/README.md#try-the-screen-designer)
or select a page in [Participant Screens](CONDITION_MODIFIERS.md). The editor changes a private copy
of the existing task draft. Apply passes it back to the enclosing editor. The
outer transaction stages media and controls project writes. Styling alone cannot
change task answers, geometry in degrees, order, scoring, or session timing.

- `core.participant_design.ScreenDesign` stores versioned overrides in the
  optional `TaskStep.screen_designs` map. A questionnaire uses its question IDs,
  other steps use `step`. An empty map is omitted. A control without a box
  follows the generated grid. Paint layers are independent of keyboard order.
  `ProjectFile.participant_style` supplies optional defaults. Resolve the
  task font, project, page and element settings in that order. Masking keeps
  its authored scene background unless the page has its own background.
  A page with its own design stores a background, including when the first
  edit was a placement. Resetting the page restores inheritance.
- `core.screen_templates` stores validated, versioned data under
  `<FPVS Studio Root>/.fpvs-studio/templates/participant-screens/<id>/template.json`.
  The library dialog reads and writes on a worker. `gui.designer_templates`
  maps fixed and repeated roles onto destination IDs in authored order.
  Capture responsive grid columns, appearance, reference placements and panels.
  Exclude prompts, answers, stimuli, paths and behavioral settings. Require the
  same roles and placement mode for full application. **Style only** transfers
  the page background and screen style, leaving individual controls untouched.
  Preview and check fit with destination content. One undo reverses the edit.
  A saved design has no live link to the library.
- For a new question workflow, keep answer rules on the task model. Map its
  draft to stable controls in `gui.designer_layout` alongside text, rating and
  option builders. Keep picture lookup, folder checks and native shape
  rendering in `gui.designer_media`. The task editor uses this board even for
  older pages without saved designs. It watches the validated picture sources
  on the selected page. Replacing a picture refreshes its Qt image without
  changing the option ID.
- Older exact pages inherit editable boxes in memory. Multi-column instructions
  keep their wrap widths as rows compress. A centered prompt above a grid can
  use the space above its first row, including when imported as a separate
  stationary label. Text-only grids expand together when Qt needs more space
  for words and selection indicators. Pictures retain their calibrated layout.
  Explicit box and style overrides take precedence, and the QML fit checks still
  run before display. Degree spacing on the authoring display is approximate.
  The preview uses authored order and an explicit submit button. Numeric input
  previews the text field. The runner owns numeric checks, shuffling, response
  keys, limits specific to the task and automatic advancement.
- For new appearance properties, extend `Style`, the shared style resolver,
  the QML component and the appropriate `designer_inspector` fields. The designer
  board hosts the same `participant/Screen.qml` as the response window.
  `designer_canvas` handles selection, snap guides and resize gestures.
  `designer_edits` owns draft changes and undo history. `screen_designer`
  coordinates those modules and owns preview lifetime. No research data is
  written by a preview.
- Save a styled study as an experimental Studio project or transfer it using
  `.fpvsbundle`. Older strict readers can reject projects with these optional
  fields. The compiled plan, sharing protocol identity and setup/completion
  `.fpvsconfig` exports exclude appearance. Creating a project from a config
  restores the task content with default styling. Content changes such as
  revised instructions and added pictures still affect playback.

## Skill Routing for GUI Work

For substantial interface changes, use the brief, research and review criteria in
[agent UI design guidance](design-docs/agent-ui-design.md). The owning AGENTS.md files
carry concise local rules; keep this document's existing product contracts authoritative.

FPVS Studio's frontend remains PySide6. Global UI skills may help agents reason about
the product experience, but implementation must keep using PySide6 widgets, the shared
component layer, Qt worker patterns, and registered pytest-qt coverage.

- Use `.agents/skills/pyside6-gui-cleanup` for widget refactors, dialog polish, shared
  component usage, status/error UX, worker/threading checks, and QAction import cleanup.
- Use `.agents/skills/pytest-qt-smoke` when GUI behavior changes need focused smoke
  coverage.
- Use `diagnose` before editing when a GUI test hangs, a modal blocks, a worker thread
  does not finish, or a layout/runtime regression is reported. Start from a single
  pytest node or focused script with an explicit timeout.
- Use `impeccable` / `delight`, `frontend-design`, or `ui-ux-pro-max` only for concrete
  PySide6 product-design questions such as Setup Wizard density, Home launch hierarchy,
  button role clarity, empty/error state wording, or visual consistency with
  `gui.components`.
- If those global UI skills suggest web, React, Tailwind, browser animation, mobile, or
  deployment patterns, translate only the relevant design intent into existing PySide6
  components and discard the stack-specific advice.
- Use `web-design-guidelines` only for `../docs-site/` or MkDocs web documentation UI,
  not for the desktop authoring app.

GUI verification uses `./scripts/verify.ps1 -Scope gui -Tier focused`
plus a documented visible manual smoke path. Registered pytest-qt coverage is retained
for an optional approved visible `full` run; use the repo precommit tier when GUI work
touches multiple layers.

Library version review makes **Update current project** primary and retains
**Download separately** as a secondary action. The canonical interaction, backup,
Results and recovery contract is [Experiment Library](EXPERIMENT_LIBRARY.md#project-version-checks).

## No-Clipping Baseline

No clipping is an initial GUI design constraint, not a later polish task. Before building
or revising a surface, define its minimum/default size and budget for realistic longest
project names, filesystem paths, button labels, validation messages, status copy, and all
dynamic states. Required controls and text must be visible without user resizing.

Registered pytest-qt coverage must show the surface at that size, process layout events,
and check both child-widget geometry and full text width. Wrapping must have enough
vertical space. Elision is allowed only when deliberate and when the complete value
remains available through a tested tooltip, copy action, or equivalent accessible
interaction.

## Shared text hierarchy

Use `components.mark_text_role(label, role)` when placing a standalone `QLabel` in
a themed surface. The shared stylesheet owns type size, weight and theme colors.
Use `NonHomePageShell`, `DialogHeader`, or `SectionCard` when the label belongs to
one of those groups.

| Role | Use |
| --- | --- |
| `pageTitle` | The page's one task or identity heading |
| `dialogTitle` | A dialog's in-content heading |
| `sectionTitle` | A named group of controls, data or workflow steps |
| `subsectionTitle` | A smaller heading for a group within a section |
| `body` | Primary instructions, authored content and data summaries |
| `supporting` | Scope, interpretation or a recovery step placed beside the related content |
| `metadata` | Compact contextual facts such as the Setup step count |

- Align the heading and its content to the same edge. Use
  `NonHomePageShell(align_header_to_content=True)` for a left-aligned heading within
  a bounded workspace. The centered Welcome title and action grid share one axis.
- Keep space within a group tighter than space between groups. Place a heading
  directly above what it names, and put field labels next to their controls using
  `QFormLayout` and buddies. Setup forms use `configure_setup_form`.
- Keep visible supporting text when it changes a decision, explains a result or
  helps someone recover. Put optional detail in a tooltip or disclosure. Preserve
  authored content and complete values when a layout deliberately elides them.
- Use tooltips to answer a practical question, such as whether an edit affects
  other conditions or a test sends markers. Omit hints that only repeat a
  text button. Keep names for icon buttons, the reason a control is disabled,
  and complete paths and measured values. Give long recording and privacy
  guidance natural breaks and check the actual Windows popup at higher scaling.
- Use `StatusBadgeLabel(inline=True)` for local readiness or progress text beside
  its subject. Keep the state explicit in words and use semantic colors. Keep
  action-specific errors beside the affected control or in the recovery dialog.

## GUI Architecture

- Use headings, alignment, spacing and dividers to group content within an
  existing surface. Give interactive lists, editors and preview canvases a
  visible boundary where it helps users locate or operate them.
- First-run startup shows a concise FPVS Studio Root Folder setup guide before the
  native folder picker when no valid root is configured.
- Home is the daily launch surface for ready projects, centered around one launch
  card with create, import, open, setup, readiness, summary metrics, and the primary
  launch action.
- Welcome and Home share the same launch-surface frame/styling so opening a ready
  project keeps a stable outer window and card treatment.
  Welcome shows `FPVS Studio Version <version>` using the running build's metadata.
  Home's four project actions use two rows at the `760x520` minimum and one row at
  `1120x720`. Empty optional descriptions are hidden; authored descriptions remain visible.
- Main-window styles use the shared palette observer and refresh the existing Setup
  page's palette. Application theme changes use fresh colors so the client area stays aligned
  with Qt's native Windows title bar and minimize/maximize/close controls.
  Shared cards and fixation-editor local styles refresh through the same palette observer.
- File groups collection and version actions under Project, alongside Import and Export.
  Help contains Tutorials, bug and feature reporting, app updates, and About.
- File > Find Action opens searchable existing commands
  with `Ctrl+F`. Conditions has a name/trigger filter that retains the selected
  editor context. Interaction and sizing contracts live in
  [GUI workflow](GUI_WORKFLOW.md#action-discovery-and-condition-search).
- Setup normally uses `1120x820`. Its persistent sidebar groups Project,
  Demographics, Conditions, Timing, Display & Session, Image Size (Display
  Geometry for masking or Character Size for native AB), Fixation, Response and
  Review. The active step has a title and step count. A single footer owns
  navigation. Bounded, top-aligned editors use an 8 px vertical inset. On short
  desktops, Setup can recover space down to a 640 px client height. Test both
  themes, representative long values and a scaled desktop. See the
  [layout map](GUI_WORKFLOW.md#frameless-setup-layout-and-copy).
- Keep field-level actions compact and reserve the larger action size for
  Setup navigation. Check the populated Timing table, including disabled and
  active frequency resets, in Light and Dark. On Character Size, verify that
  hidden image-only rows leave the character height beside the viewing geometry.
- Demographics puts **Add question** above the question outline. **Move up**,
  **Move down**, option actions and question management share one compact row
  beneath the outline and editor. **Required** sits beside the response type.
  The outline and answer options scroll independently while actions stay visible
  at `1120x820`.
- Project uses two aligned sibling cards for Project details and Experiment setup,
  with distinct headings and compact field labels. Its description
  is optional, editable and persisted; refresh preserves pending project-name edits. Idle **Next** stays
  enabled on incomplete steps and reports the current blocking requirement in an
  actionable modal when clicked, preserving the step and drafts. Page opening and
  typing do not trigger dialogs. Image import, normalization and display verification
  still disable Next while busy, with separate concise status; the former
  `To continue` footer and `Show field` action are removed.
- Conditions is a combined guided setup area for condition list/actions, names,
  triggers, instructions, modality selection, Base/Oddball image-folder selection, typed word-list
  authoring, manual condition add/duplicate/edit, and image normalization. It uses compact list
  rows and source cards, separating `All conditions` repeat settings from
  `This condition` fields. Image sources have keyboard-accessible full-path details
  and copy. The highlighted condition's Base Images and Oddball Images buttons open
  folder pickers and use worker-backed fresh-source imports without image previews.
  Instructions use an Edit Instructions dialog with Save/Cancel; empty Save clears
  the instructions and Cancel preserves them. Default and short condition names
  are accepted subject to core's existing nonempty name schema.
  Conditions uses the available vertical space for its list and word editors;
  its details retain their natural height above the source area. Ready Conditions
  has aligned navigator/editor tops, with search above the list and no routine hint. See
  [GUI workflow](GUI_WORKFLOW.md) for mode labels and sizing acceptance.
  Raw image-folder selection is permissive; uniform rectangular sets are valid native inputs, while inconsistent
  dimensions within a set are handled by the guided normalization flow when advancing
  from Conditions. Image normalization/materialization remain image-only paths. Existing
  conditions retain their variants and runtime transforms. A
  single Participant Screens workspace is available here and from the sidebar.
  The sequence separates before and after pages around the stimulus stream.
  The editor for a selected page, response rules, appearance and test answers
  all use the same window. Add a question, choose a preset or build a custom
  task. **Responses** exposes the existing exports and rebuild actions.
  Assignments and detached Apply/Cancel behavior are preserved within the nine-step wizard;
  task media is staged until Apply and stored beneath the active project's
  `stimuli/task-assets/<task-id>/`. Before answers use ordinary task exports; the
  readable root CSV remains after-only. See `CONDITION_MODIFIERS.md` and
  `POST_CONDITION_QUESTIONS.md`.
- Setup keeps nine steps. Conditions → Specialized Paradigms opens the native
  Attentional Blink stream designer or the condition's recall questions. In
  FPVS-Oddball it offers a new letter-stream study, Explicit detection and a
  shortcut to the existing Masking draft. The standalone image visual editor
  stays outside the guided workflow.
- Fixation and Response are split guided setup areas: Fixation handles color-change
  schedule/timing, while Response handles accuracy tracking, response key/window,
  appearance, and preview.
- Open Project is the Welcome entry point for Manage Projects
  and the first, primary action with initial focus and Enter activation. Use the
  [desktop palette](DESIGN.md#colors) for its color.
  Create Project, Import Project Bundle and Change Root Folder remain secondary actions.
  Manage Projects opens known projects or moves project folders to the Windows Recycle Bin with
  confirmation. Import Project Bundle uses the same reviewed `.fpvsbundle` import workflow
  exposed in the File menu, and Welcome accepts dropped local `.fpvsbundle` files while
  keeping modal staged progress visible. Successful bundle exports remain on a persistent
  result page until the user opens/copies the destination or selects Done. Bundle export
  can assign a distinct project name to the portable copy without changing the open
  project, and imports always target the configured absolute FPVS Studio Root Folder.
- Settings uses a left category column and a right content page with a category heading
  and plain sections. The single keyboard list includes Gamepad & Input on Windows.
  Advanced and Experimental end the main list. Account sits below a divider above
  the version. The content scrolls vertically when needed
  while navigation and Close remain reachable. Its exclusive Light/Dark/Auto toggle
  on Appearance applies a persisted computer preference immediately.
  Auto follows the OS theme. Existing root/template, run export, Recording Reminder,
  Test/Pilot, recording, developer and diagnostics workflows retain their eligibility
  and callbacks. App preferences remain outside project files. Shared dialog headers
  and form-control styles also cover the staged Presentation and Participant Screens
  editors. Exact layout, persistence/error behavior and sizing acceptance live in
  [Settings appearance and layout](GUI_WORKFLOW.md#settings-appearance-and-layout).
- The current Setup Wizard does not expose Advanced buttons; dense/internal support
  pages should remain behind guided workflows unless a future plan explicitly
  reintroduces them.
- GUI code may coordinate document services and runtime launches, but core validation,
  compilation, session planning, and runtime flow remain outside widgets.
- Keep presentation refreshes demand-driven: hidden Home/Assets/Run pages defer
  document notifications until shown, and closed Find Action refreshes on reopening.
  Buttons use the theme's hover, pressed and keyboard focus styles. Primary buttons
  use a focus border that contrasts with their fill in both themes.
  Shared text fields and dropdowns use the teal selection pair. Focused lists and
  tables show a contrasting outline at the same border width. Disabled labels use
  a readable muted foreground in both themes.
  AB previews share derived descriptions within one edit only. Manage Projects scans
  through the app-owned job lifecycle with loading, close and retry states; see
  [GUI responsiveness](GUI_WORKFLOW.md#authoring-and-project-discovery-responsiveness).
- Settings > Recording embeds the shared hardware editor with Apply to Project,
  Save Default Settings and Use Computer Default actions, without nested editors.
  It exposes project BioSemi/TriggerBox serial-port selection.
  actiCHamp parallel output has a separate hexadecimal address selector with
  metadata-only Windows detection and shared sampling-rate/pulse controls.
  Other serial parameters and fullscreen policy remain backend/runtime contract
  values. Windows and Mac launch offer a monitor selector only when multiple
  independent displays are connected; the operating system's current primary monitor
  is selected by default. See
  [Launch](GUI_WORKFLOW.md#launch) for selection and refresh-check behavior.

## Verification

- Run `./scripts/verify.ps1 -Scope gui -Tier focused` locally.
- Document a visible/manual smoke path for the changed surface.
- Add or update registered pytest-qt no-clipping coverage at the documented
  minimum/default size, with realistic long content and relevant dynamic states.
- Setup Wizard layout changes must update compact no-clipping coverage in
  `tests/gui/test_setup_wizard_shell.py` for all nine steps at `1120x820` and affected
  Conditions/dialog coverage. Exercise the native AB modal at `1024x620` and
  `1080x720` in both themes, including preview cancellation.
- Do not run Qt unless the user approves a safe visible environment. Use the optional
  `full` tier with explicit opt-in, and do not use offscreen execution.
- Run `./scripts/verify.ps1 -Scope repo -Tier precommit` when GUI changes
  touch multiple layers.


## Setup text hierarchy

Apply the [shared text hierarchy](#shared-text-hierarchy) throughout Setup. Preserve
participant-authored instructions and information needed for the current decision.

Use one task heading per step. Top-aligned content shares an 8 px inset and uses
bounded workspaces. Project, Review and ordinary image geometry use the same 1040 px
cap as the wider setup pages. Field labels belong close
to their controls: Project and Timing use stacked labels, while denser forms align
labels consistently against the input column. Shared form treatment lives in
`components.configure_setup_form`; retain the frameless shell and bottom navigation.

Visible descriptive text must help with the current field, explain a consequential
action, or resolve a current error. Avoid repeating the page title, control label,
completed state or another step's settings. Conditions owns source selection and
the participant-instructions dialog. Timing owns ordinary FPVS shared frequency and
confirmed per-condition overrides, stream-only seconds and total presentation counts,
with a compact Display refresh rate selector for resolving durations on the same page.
It edits the shared display target, synchronized with Display & Session. Display also
owns the optional Check refresh rate action and background.
Timing keeps shared refresh/frequency/cadence controls in one toolbar above a table
that uses the remaining height; native AB retains its dedicated timing surface.
Display & Session has two soft-framed columns with shared section headings; the three
reuse choices use compact semibold field labels. Image geometry uses two cards for
stimulus size and calibration, Response pairs its controls with a cross preview,
and Review uses an aligned summary grid with Session spanning two rows. Side-by-side
cards share top and bottom edges, with content anchored at the top. Timing retains the `experiment` key
and timing aliases; display/runtime/session open the combined step. Show a concise verification
result and current errors inline; technical monitor observations remain in tooltips.
Keep **Edit condition order...** only in Display & Session. It opens the
**Pseudorandom Condition Order Editor**, where dragging conditions within fixed block
headers sets the saved order; Alt+Up/Down provides keyboard moves. Timing defers saved-order conflicts to Session
so this sole entry stays reachable; Save order still commits staged timing/counts atomically.
Keep Next's blocking guidance in its click-triggered dialog, without a duplicate
footer hint. Participant-authored instructions
and actual validation rules are preserved.
