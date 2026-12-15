# Post-condition Questions

In **Setup > Conditions**, select a condition and open **Participant screens**.
The sequence lists individual questions in their presentation order before and
after the FPVS stream. **Add activity** includes counting, memory and masking.
**Custom tasks** opens the advanced editor. Question changes leave the image
stream, presentation frequency and fixation schedule intact.

## Authoring and participant flow

Use **Add question** under **Before** or **After** to open the question editor
inside Participant Screens. Each action adds one blank, required, self-paced,
unscored Yes/No question. **Edit question** opens the selected page without
adding anything. Each phase keeps its own order.

- In **Question order**, use **Up** and **Down** to move a page. **Duplicate**
  copies the selected question and its appearance with a new question ID.
  **Remove** deletes one page. **Unassign set** removes the entire set from
  the selected conditions.
- Edit the wording, response type and answer rules beside the live preview.
  The controls change with the response type. Single and multiple choice,
  short and long text, numbers and ratings are available.
- **Edit appearance** opens the screen designer for that page in the same
  window. Experimental Windows Studio applies the saved layout during playback.
  **Layouts…** previews saved designs with this question's own wording and
  answers. Use **Style only** across different question types. **Reset page**
  returns to project defaults. The task runner controls answer rules and the
  order of randomized options.
- **Test answers** exercises the entire set in a basic layout. Participants can
  change a selection before pressing **Continue**. **No** is a valid answer.
  Previewing a page or testing answers creates no participant results.

Assignments start with the selected condition. Use **Choose conditions** to
change the scope. For an existing shared set, private edits create a separate
copy. Select **Edit shared questions** to update the common definition.
**Back to sequence** keeps the question edits in the Participant Screens draft.
**Discard changes** returns without those edits. Check the affected condition
count on **Apply**, then save in Setup. **Cancel** discards the outer draft.

Before questions run ahead of protected counting and memory start screens.
After questions run after every presentation, following any modifier-owned
post-task steps. Simple before editing accepts compatible single-screen,
self-paced questionnaires in ordinary unmarked pre-condition modules.
Specialized, timed, branching and modifier-owned tasks keep their own editors.
Before answers retain ordinary task journals and exports. The readable CSV
below covers only marked after questions.

`core/post_questions.py` owns basic question factories and assignments, plus marked
after-question definition versions. `PostQuestionsDialog` selects the phase and
defaults to after-condition for existing callers. `TaskModule.simple_post_questions`
explicitly identifies the after-only readable flow.
Unmarked advanced, legacy, counting, memory and AB responses retain their existing
exports and are not automatically included in the readable view. A marked flow must
remain a single pass with explicit submission, without branching, repeats or retries.
Incompatible advanced changes are reported rather than flattened.

Session compilation attaches a frozen `PostQuestionnaireContext` to each marked
`TaskModuleSpec`. It captures original condition names, one-based chronological
condition presentation number/count, authored question definitions and answer labels.
It does not use the task-module repetition index as a condition presentation number.
Definition versions hash the authored question before any option shuffle. Columns
are identified by module, question and definition version, so participant seeds and
option shuffles do not change their meaning.

## Readable CSV

The main results entry point is `View > Open Participant Results Workbook`. Its Task Answers
sheet includes both before- and after-condition answers with original wording when
retained. See [runtime exports](RUNTIME_EXECUTION.md#exports) for the consolidated
workbook, historical unavailable-label rules and private research records.
Historical compact post-task wording and labels can be recovered read-only from the
typed retained contexts and original journals below; loading never updates those sources
or substitutes current editable questions.

The active project can also own the legacy `post_condition_responses.csv` directly in
its folder. Full diagnostics automatically derives it. Compact mode preserves
any existing CSV and generates it only through **Rebuild responses**. Both modes
retain the original context and answer journals required for rebuilding.
In Participant Screens, expand **Responses** for **Open Responses Folder**
and **Rebuild responses**.
The folder action opens the active project folder independently of any detailed
run folder. Its tooltip and accessible description expose the CSV filename
and full path.

Each attempted condition presentation with assigned questions occupies one row.
Participant, numbered session/visit, original condition name and presentation number
come first. Question answer columns follow, then response-time and status columns.
Stable execution, session, run and condition identities distinguish fixed-seed runs,
different participants and repeat visits. Never-started future presentations do not
produce rows. Authoring, preview and saving settings do not create the CSV.
`FPVS stream completed` records Yes, No or Unknown separately from later question
and session completion; a question abort does not erase completed stream evidence.

Headers combine the original prompt with a module/question/version suffix. Equal
prompts from different questionnaires are distinct. Editing a question adds a column;
unchanged questions keep their columns. New columns are additive and earlier rows
retain their original meanings. A suffix collision or conflicting definition produces
an explicit error. Unicode, quoting and multiline values use ordinary CSV encoding.
Spreadsheet formula protection applies to all authored text, including headers.
Unrecognized manually added CSV columns stop rebuilding and preserve the annotated
file for review rather than silently blanking those values.

Answers use original displayed labels such as Yes and No, entered text or numeric
values. Zero remains a real answer. A partial unsubmitted selection is not accepted
as an answer. Status distinguishes answered, unanswered, not assigned, not presented,
aborted, timed out, invalid and interrupted values. Missing responses after abrupt
loss are conservatively interrupted; absence of a journaled answer alone never proves
that a question was not displayed. `not_presented` requires an orderly terminal flow
that did not start that questionnaire. `not_finalized` means the session has no
durable terminal status; the last recorded stage does not prove a process is live.

RT columns are seconds using the existing question-response clock, from the question
screen to submission. They are not stimulus-onset RTs or export timestamps.
Detailed correctness, scores and all raw attempts remain in the ordinary task exports.

## Durability, recovery and privacy

The existing per-answer task journal is the canonical first durable answer write.
Unexpected task exceptions reconcile already journaled answers into ordinary raw
exports. Full-mode journals remain in run folders; question-bearing compact journals
are retained under `logs/.task-response-checkpoints/`, with execution identity preventing
same-plan visits from sharing an answer journal.

`runtime/post_condition_responses.py` retains a small original context and stage
snapshot under `logs/post-condition-responses/`. It contains definitions and original
journal paths, not a second copy of participant answers. It survives completion and
cancellation, unlike temporary condition-recovery plans. Rebuilding reads these
snapshots and original journals, without consulting today's editable questions.
An unfinished final journal fragment preserves its valid prefix; malformed complete
records are reported for review.

In Full diagnostics, projection runs outside frame playback, after presentations and
during orderly abort/error finalization; compact mode leaves CSV generation to the
explicit Rebuild responses action. It uses the project reporting lock and existing atomic CSV
writer. If Excel locks the CSV, the prior file remains intact and the durable answers
and context remain available. Close the CSV in Excel, then use Rebuild responses to
retry. A derived-view failure must not discard canonical answers or prevent ordinary
research export finalization.

Paths resolve beneath the active project and reject escaped or redirected CSV
targets. Changing the project display name does not move the file. Ordinary bundles
and clean Library preparation keep their positive content inventories; root response
CSVs and research logs are excluded. Legitimate stimulus CSVs remain eligible for
ordinary bundles. Raw answers do not enter application logs, generic summary sheets or
the authored project/config. The dedicated Task Answers workbook sheet is local
participant research output, and remains outside authored bundles and shared reports.

## Visible acceptance

Open Conditions at 1120×820 and Participant Screens at its 1100×720 minimum
and 1360×840 default, bounded to the available display. In both themes, add
long questions and answers to both phases. Check one blank question on add,
no addition on edit and separate orders after saving, reopening and compiling.
Duplicate a page with a layout override, change one copy and check both previews.
Try a valid and invalid response through **Test answers**, then return to the
selected question. Check private and shared assignments, cancellation and Apply.

The stand-alone question editor has a 1000×680 minimum and 1360×840 default.
Its basic answer test has a 700×500 minimum and 760×560 default. In the integrated
workflow both editors use the existing workspace. Verify the **Responses**
toggle, empty and populated states, rebuild progress and errors, full path
tooltips and clipping. On the intended acquisition machine, confirm that
participants can change answers before Continue and Escape preserves earlier
submitted answers.
