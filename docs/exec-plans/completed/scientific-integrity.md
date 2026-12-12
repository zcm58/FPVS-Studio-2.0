# Scientific integrity repairs

Status: Completed

The December 12 review used synthetic participants and devices. These repairs
leave historical run plans, scores and raw evidence intact.

1. New scored schedules reserve the complete response window in the existing
   stream. Exact authored duration boundaries follow [RunSpec](../../RUNSPEC.md).
   All 30,000 conversion cases agreed and 1,536 pinned control plans matched the
   earlier digest. The 100-visit replay used simulated responses.
2. A retryable participant workbook can fail after completion evidence is saved.
   Workbook readers reject inconsistent fixation data. The latest single visit
   uses recorded time. Ties need review. See [runtime](../../RUNTIME_EXECUTION.md)
   and the [handoff contract](../../PROJECT_CONFIG.md).
3. Project creation claims a new directory. A stale editor must reopen before
   saving. Restore checks the displaced inventory. Tests covered concurrent
   saves, changed stimuli, locked files and missing project metadata.
4. The Studio and Toolbox handoff passed the synthetic BDF round trip and
   relocation cases. Separate Toolbox changes own filtering, identity, QC
   and analysis. Physical timing and release acceptance remain separate.
