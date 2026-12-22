# General gamepad input

Status: Completed

## Brief

Impeccable mode is Operate. Researchers and RAs need one place to connect a
controller, bind Continue, fixation and allowed task keys, then test them. Keep
Explicit Detection answers in its own response setup. Group the controller
and live status above aligned action rows. Group the test tools separately.
Use the existing scrollable Settings shell, keep tab order aligned with the
controls, and move device-specific advice to help or actionable error states.

## Implementation

- [x] Preserve existing local files, reject conflicting bindings and support
  changing and clearing individual assignments. Keep detection verification.
- [x] Route fresh presses to the active role only. Keep navigation, task keys,
  practice, acquisition and detection separate. Keep hardware polling away
  from the stimulus thread and keep fallback evidence.
- [x] Exercise simulated XInput and joystick devices, held buttons, loss,
  cancellation, keyboard fallback, native settings and assignment geometry.
- [x] Verify runtime, engine, GUI, repository and operating instructions.

## Decision

Reuse the established controller picker, button monitor, diagram and visit
snapshot. Do not synthesize system keystrokes or attach device settings to
projects. Keep keyboard timestamps intact and mark controller fixation events
as frame observations. Reuse the all-or-nothing frame fallback for those runs.

## Windows timing decision

Both Windows APIs report digital state. Neither records switch closure. Use
the same monotonic clock immediately after each presentation flip returns
and when a new button press is observed. Runtime associates the observation
with the cue it actually scored. Keep frame-based scoring for affected runs.
Report the measured interval before each press and the longest unobserved
period for the entire stream. Leave unrelated exports unchanged. This also
preserves the distinction between a missed target and possible input loss.

A nominal 3 ms event wait measured roughly 16 ms at the median on this PC.
A worker-only 2 ms sleep reduced the median gap to about 4.1 ms in the
loaded 120 Hz synthetic deadline comparison. No system timer configuration
changed. The worker keeps one timestamp per displayed frame, records fresh
presses and tracks a running maximum gap. No controller reads, thread joins
or new trigger callbacks run on the timed display path.

## Verification on Windows source

- Native visible Qt, light and dark, 860 × 560 and 1000 × 680 Settings.
  Checked General, offline and live input, two-key and ten-key layouts,
  460-pixel-wide assignment, detection at 720 × 520, dynamic Tab order,
  verification and reset. 165 selected Qt cases passed. An overlapping
  screenshot run interrupted focus on three participant screens in an earlier
  pass. Repeated the suite with exclusive window focus. Impeccable reported
  no layout findings. Visual checks found and corrected oversize highlights,
  an unnecessary scrollbar and focus order.
- The 120-second simulated load check ran 7,200 clock steps and 30,151
  reads. All 120 programmed 100 ms presses were captured. The paired-bar
  task scored 80 hits and 40 single-bar false alarms. Median poll gap was
  2.997 ms and p95 was 7.565 ms. The largest gap was 115.075 ms during
  concurrent test work. This motivated a run-wide coverage export, including
  a regression for a long gap with no presses. The synthetic process used
  1.29% of a CPU core on average.
- Ten decorated 800 × 500 PsychoPy oddball runs used Test ID 0, a temporary
  monitor profile, neutral images, event keyboard, disabled strict timing,
  simulated XInput or joystick and a log-only backend. All 2,500 compiled
  frames ran and all 60 scheduled markers, including 50 oddballs, matched
  their planned frames. Stimulus interval medians ranged from 16.664 to
  16.668 ms. Maximum stimulus interval was 17.081 ms. One warmup interval
  reached 32.20 ms. All 14 scripted presses scored, plus four practice hits.
  The last disconnect export retained the first answer, flagged the loss
  and showed a 2,600.426 ms final gap. The next visit had a longest gap
  of 2.978 ms and both answers. No real participant data was used.
- Focused verification passed for core, GUI, engine, runtime and docs.
  Repository precommit passed 7,697 tests and 24 subtests with 43 platform
  or permission skips. The final targeted run included the added sampling
  coverage cases and passed 334 tests with one Windows symlink skip.
  Changed-file lint and Windows type checks passed.

## Lab checks

1. In Settings > Gamepad & Input, choose the correct source. Assign Continue,
   Fixation response and two task keys. Check the lit controls, held buttons,
   release between screens and optional reconnect. Verify the keyboard fallback.
2. In Specialized Paradigms > Explicit Detection, assign independent Yes and
   No buttons. Confirm the visit check requires both and a fresh release.
3. In a private Test Mode study, enable detailed exports. Compare the scored
   events with gamepad_responses.csv and gamepad_sampling.csv. Validate one
   wired and one wireless setup using simultaneous display and switch timing
   references before using the observations for absolute latency claims.

Physical controller, installed fullscreen, photodiode and EEG receiver
qualification remain separate from these Windows source checks.
