# Katie’s Studio 4.0 status

Status: Active

Updated December 23, 2026 · [Detailed roadmap and evidence](studio-researcher-roadmap.md)

**Candidate** · Studio `codex/studio-4-integration` with Toolbox `experimental/main`.
Source changes after the preview build still need a fresh installer. No release
decision has been made. The first target is the January 2027 detection pilot.

## Original requests

| Phase | Available in source | Still needed |
| --- | --- | --- |
| 1 | Experimental baseline, mixed studies, portable media and Review | Baseline saved |
| 2 | Monitor selection, refresh validation, calibrated image sizing, preloading and timing diagnostics | Compare real stimuli and qualify mixed-rate monitors in fullscreen |
| 3 | Setup navigation, custom resizes, fixation colors, image-order report, whole cycles and custom contrast backgrounds | Confirm appearance on the lab display |
| 4 | Explicit detection, saved trial order, responses, scoring and per-condition EEG markers | Pilot 40 nine-image trials with the study images. Verify the marker plan and physical receipt for the target and matched neutral codes. |
| 5 | Independent Continue, editable and repeatable tutorials, safe stop and linked restart, markers 58 and 59 | Verify marker delivery and resumed collection with the recorder |
| 6 | Gamepad mapping, input checks, generic fallback and source stress tests | Physical controller, second PC transfer and approved beta |
| 7 | Integrated 4.0 preview, maintenance, bar and border fixation, demographics testing and Toolbox handoff | Qualify the rebuilt installer, upgrades, repair, rollback and uninstall before promotion |

**Setup → Conditions → [Specialized Paradigms](../../GUI_WORKFLOW.md#specialized-paradigms)**
groups Explicit detection, Masking and a separate Attentional Blink study.
Existing Masking and Cognitive Load studies use the shared Qt task layout in
Setup and Windows visits. No resave is required. The [Windows handoff](../../ENGINE_INTERFACE.md#windows-studio-participant-pages)
keeps frame-timed fixation, stimulus streams and markers on the native path.

## Follow-up requests

| Request | Decision or next step |
| --- | --- |
| 8A · Contrast preview | In Image aperture, compare black, dark gray and neutral gray at a chosen contrast. Set the playback color in Display. |
| 8B · Image apertures | Setup → Conditions → Image aperture offers Gaussian and Soft edge. Studio stops a run if the aperture erases an image. Pilot the width and radius with the study images. |
| 8C · Lock a study after piloting | Set the six-digit passcode from Setup → Review. Locked studies require the passcode before Setup opens. Protected bundle transfer is in source. Qualify the rebuilt Preview on both lab PCs. |
| 8D · EEG event markers | Event Markers follows Conditions and offers opt-in markers at every standard FPVS image onset. Confirm the study-specific emotion assignments and qualify BrainVision receipt and optical timing with the rebuilt preview. |
| 8E · Review missing visit versions | Use **Review visits** in Experiment version history. Assign or clear a saved version with a reason. Toolbox labels the assignment during cohort review. |
| 8F · Version archiving and bulk assignment | Archive older saved versions from history. In **Review visits**, select unassigned visits at once or choose a range, then apply one version and reason. |
| 8G · Review repeated presentations and retries | In Toolbox cohort import review, select a visit and open **View presentations…**. Compare Studio's numbered presentations and attempts across visits. Verified in source with two linked restarts. |
| 8H · Fixation lead-in marker | In **Event Markers**, enable **Fixation lead-in** and choose an unused code. The first base image keeps the condition code. Synthetic BrainVision checks produced identical Toolbox analysis with shared oddball codes 55 and 100. The post-push stress sweep also passed linked retries and locked transfer. Qualify marker receipt and optical onset on the lab setup. |
| 8I · Manual-test follow-up | Tutorial can use the starting FPVS image condition’s base and oddball images during short fixation practice. Image Resizer accepts a new folder name and offers New Folder in the picker. Windows source regression passed. |
| 8J · Project setup | Project uses one column with inline name validation. The fixation preview uses the shared dialog transition. Windows source checks passed. |
| 8K · Dedicated Setup steps | Display calibration leads into Image Size before Timing. Session owns order and repeat visits. Tutorial follows Fixation. Counts stay visible across Review, with compact settings rows and direct edit links. |
| 8L · Studio display defaults | Settings detects connected displays and saves separate Studio and experiment roles. New projects inherit saved resolution, refresh target and optional measured width. Setup can restore those values. Use Windows Identify or preview the Studio display. Qualify with the lab monitors. |
| 8M · Event Markers setup | Configure the project marker map after Conditions and preview the first oddball for each ordinary FPVS condition. Tools → Stimulus Planning holds Target repeats and the calculator. |
| 8N · BrainVision pulse start | Confirm pulse-start markers in Recorder 2 at launch. TriggerBox met the 10 ms software minimum during 6 Hz playback. Verify electrical pulses and optical onset on the lab rig. |
| 8O · Whole-study export ordering | Studio reserves each roster sequence before publishing and serializes overlapping exports. Source tests cover interrupted writes, racing exports, and collection reopening. |
| 8P · actiCHamp bug hunt | USB and parallel pulse timing, failed-marker evidence, Trigger Tester validation and Recording Setup teardown were checked with synthetic devices. Verify actual Recorder 2 receipt, electrical pulses and optical alignment on the pilot rig. |
| 8Q · Setup layout | Display keeps calibration visible. All Setup steps use the shared full-width layout and aligned navigation. |
| 8R · Tutorial and Timing | Edit practice on the Tutorial step and enable a custom stimulus rate in an individual Timing row. Timing previews the base and oddball sequence, counts and stimulus time using the planned display frames. |

**Separate research question** · Compare prior angry-base and neutral-base
results when the original evidence is available.

Keep this page brief. Record implementation details, test evidence and lab
acceptance in the roadmap. Update both at each milestone.
