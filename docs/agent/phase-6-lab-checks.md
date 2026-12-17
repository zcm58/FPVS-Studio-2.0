# Phase 6 lab worksheet

Use only synthetic data in an isolated Studio root. Keep the last qualified
installation and a separate, unchanged pre-upgrade project copy. Do not
save into an active study. Use the approved test configuration for your lab.
Record each check as pass, fail or untested and retain the supporting file
locally. No real participant identifiers belong in the issue log.

**Record before starting** — operator, date, machine alias, Studio and Toolbox
builds or commit IDs, OS, GPU and driver, display model, connection, resolution,
scaling, refresh rate, controller model and input mode. For acquisition add
receiver software, device, sampling rate, marker interface and pulse settings.
Save the planned tolerances for timing, drop rate and optical-to-EEG latency
before collecting measurements. Apply the lab's thresholds to both builds.

## 1. Check the controls on Windows

Use **File > Import > Project Bundle…** for each supplied synthetic project.
The fixture expectations below use a 60 Hz display. Select the intended
participant monitor. Enable **Experiment Test Mode** after each restart.
Use ID 0, Pilot off, EEG output disabled. Do not use these runs as EEG evidence.

- [ ] **Controller setup** — In **Settings > Gamepad & Input** record
  the input source, slot and button labels. Check XInput for Xbox or
  Logitech X mode and Windows joystick for supported D-mode or generic
  devices. Compare with **Windows Game Controllers…**. Verify each
  action, holds, two buttons together, unmapped buttons and Clear.
  After changing mode, reconnect, refresh and reassign. Test a receiver
  disconnect and slot changes with a second pad where available.
- [ ] **Button diagram** — Use **Test controller…** with each pad and select
  the closest layout. Compare presses, releases, the highlighted button
  and the action text with the physical controls. Include shoulder buttons,
  D-pad, both stick clicks, a quick tap and a chord. Check **Generic gamepad**
  on an unnamed device and when a branded layout does not match. Confirm
  XInput names or Windows joystick numbers stay consistent as you change
  the drawing. Note any mismatch with the model, driver and
  input mode. Check both normal and reduced motion. Verify the optional
  **Test reconnect** waits for loss and return, then requires a new press
  and release. Check the saved assignments are unchanged. Cancel once,
  then verify the prelaunch dialog only asks for the two responses.
- [ ] **Navigation** — Assign Continue. Hold it across a page change.
  Only one page should advance. Release and press again. Disconnect at
  an untimed prompt and use the displayed keyboard shortcut for the rest
  of that visit. Check the warning after playback. Relaunch unplugged to
  check **Use keyboard** and Cancel. Reconnect and test again.
- [ ] In the supplied **Navigation** study, press **Space** for the red
  targets. If you changed the response key, follow the key prompt. Confirm the large
  white practice cross and press **R** after three hits. Complete practice
  again, then continue. Confirm the experiment returns to its own cross.
  Continue should neither score a hit nor shorten a stream.
- [ ] **Detection** — Try Continue while a question is open. It must wait
  for an answer. With the provided keyboard or mouse setup, the correct
  responses are **Yes, No, No, Yes**. There are four nine-image trials.
  The square is fifth in trials 1 and 4. Check four saved decisions, zero
  omissions and 360 stimulus frames. If qualifying gamepad answers, enable
  them on a separate copy and map Yes and No to distinct buttons.
  On each launch try a wrong press, then press and release Yes and No
  in order. Verify the four answers, control numbers, source and outcomes.
  On another run disconnect during a question. Expect an interruption,
  one disconnect omission and intact earlier answers. Confirm recovery
  requires fresh verification when gamepad questions remain.
- [ ] **Mixed** — Import onto a second workstation with the original source
  unavailable. Verify the instructions, memory pictures, counting prompts
  and masking displays. Check one baseline, all four activities, saved
  responses and 480 stimulus frames. Do not count instructions or response
  time as stimulus time. Recheck recognition selections and repeat launch.

## 2. Verify the screen and installed build

- [ ] Compare a qualified baseline and candidate with the same compatible
  project, image files, timing settings and fixed seed. Run on the intended
  participant display in fullscreen, then repeat with different desktop
  scaling on the operator display. Confirm placement, sharpness, physical
  image size, fixation and text at each transition. Test loss of focus and
  a clean relaunch. Keep source and installed results separate.
- [ ] Record measured refresh, planned and delivered frames, maximum
  interval, dropped frames, onset and final offset. Align a photodiode
  trace with the recorded event stream. Check the first and last stimuli
  and repeated oddballs against the predeclared tolerances.
- [ ] For Mac source support, use a physical Mac to check native startup,
  Retina scaling, setup, keyboard and display selection, local playback and
  a bundle round trip. Record OS and CPU separately. Windows acquisition
  qualification does not transfer to macOS.

## 3. Check early stopping on the EEG system

Use an authorized bench recording without a research participant. Use a
fresh synthetic project and a lab-approved dummy recording ID. Turn **both
Test and Pilot off**. Confirm the selected port, recording software and
recording start before launching. Keep operator notes and the raw files.

- [ ] **Navigation** has repeat sessions enabled. Finish streams 1 and 2,
  press Escape midway through 3 and save recording A. Each completed
  stream lasts 600 frames and has one start and twelve oddballs. Expect
  starts 1, 2, 3, a partial set of 55s in stream 3 and one **58**.
- [ ] Start a separate recording B. In **View > Interrupted Sessions**
  select **Continue Session…**. Confirm the same dummy ID and color
  setting. Expect **59** before activity, then starts 3 and 4, each with
  twelve 55s. No 1 or 2 should replay. A normal finish has no 58.
- [ ] Verify receiver codes and idle gaps on the saved files. Check for
  missing, duplicate or combined pulses. An optional second interruption
  should produce 59 then 58 in that visit. A standalone rerun must have
  no 59. A crash can prevent a final marker. Preserve partial files.
- [ ] Compare **Help > About** with the recorded numeric codes.
  In Toolbox, import the supplied Navigation setup to inspect the mapping.
  For actual visit evidence export the synthetic whole study from Studio
  and use **File > Review Studio Cohort** in Toolbox. Confirm incomplete
  visits remain separate, inspect the linked recording, and review actual
  marker samples. Do not splice recording clocks or accept a partial block
  because an earlier onset was present.

## 4. Approve and run the limited beta

- [ ] Agree on testers, scope, dates and stop criteria before inviting
  anyone. Have testers import a copy, edit a tutorial, preview it, run the
  controls and recovery checks, inspect answers and reopen in Toolbox.
- [ ] Record build, check, expected and observed behavior, severity,
  evidence location, owner, fix revision and retest outcome. Stop affected
  acquisition on timing, marker, identity or data-loss failures. Keep the
  failed evidence. Use the original project copy with the qualified build
  for rollback. Older Studio versions may reject new participant designs
  and font manifests. Never delete fields to force a downgrade.
- [ ] Document exclusions, unresolved issues and sign-off separately from
  the decision to promote. Approved installers require a separate clean
  Windows installation, upgrade and rollback rehearsal.
