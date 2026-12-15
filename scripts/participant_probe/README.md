# Qt Quick and PsychoPy handoff probe

This Windows source experiment exercises two ways to show the same participant
pages around one real Studio image stream. It does not modify the app, read a
study or create a visit. Use only synthetic inputs. See the
[Phase 1 decision and scope](../../docs/exec-plans/active/participant-screen-designer.md).

## Try the screen designer

Double-click [Try screen designer.cmd](Try%20screen%20designer.cmd) in this folder.
Switch pages at the top to try multiple choice, a short answer and a multiline
answer. Select a layer, move it, adjust its font or background, then choose
**Preview**. Submit or Escape returns to the canvas. This disposable demo
discards edits when you close it. To save changes, open **Edit appearance…**
from [Studio's task editors](../../docs/GUI_WORKFLOW.md).

Double-click [Try masking colors.cmd](Try%20masking%20colors.cmd) to open the
factory Masking Color identification page. It uses the same disposable editor.

The editor previews authored positions and colors. It does not simulate actual
masking, scoring, calibrated size or the participant's randomized choice order.

## Try the Phase 2 components

Double-click [Try participant screens.cmd](Try%20participant%20screens.cmd)
in this folder. The windowed example runs on the source checkout and uses
synthetic pictures. Study four pictures, continue, select four out of eight
and submit. Try selecting a fifth, then revise a choice. On the last screen
choose a rating, type an optional explanation and finish. Escape closes the
demo. Responses are discarded. There is no timed stream or recording.

Tab and Shift+Tab move through available controls. Space or Enter activates
a focused button. Enter inserts a newline in the explanation. The light final
page and dark picture pages demonstrate per-screen styling.

Run the same examples in a preview window or a smaller participant window
from the checkout root.

```powershell
$env:PYTHONPATH = (Resolve-Path ./src).Path
.venv/Scripts/python.exe -B -m scripts.participant_probe.components
.venv/Scripts/python.exe -B -m scripts.participant_probe.components --participant --small
```

For the [screen contract](../../docs/FRONTEND.md#participant-screen-components)
and visible checks, use `tests/gui/test_participant_screen.py` with the
same Qt opt-in as the handoff tests below. The rest of this guide covers
the separate Phase 1 handoff comparison.

## Check repeated Windows participant launches

On an available Windows desktop, run the following command from this checkout
with `src` on `PYTHONPATH` and the Studio Qt environment active.

```powershell
python -B -m scripts.participant_probe.soak --visits 20 --cycles 4
```

Each visit opens a fresh Qt presenter. Each cycle advances an instruction,
crosses both handoff covers and selects a synthetic picture. Every fifth
visit except the last one tests Escape. The next launch must still work.
The probe checks for leftover windows and stages after every visit. Compare
the final warmed samples of private bytes, working set, process handles
and GDI and USER objects in the JSON log. Initial Qt allocations will
include caches. This check measures neither GPU memory nor stimulus timing.

## Try the short condition

In this checkout, double-click [Try picture memory.cmd](Try%20picture%20memory.cmd)
on the Windows test machine. Use the primary display at 100% scaling and 60 Hz.
Allow about nine seconds for startup on this machine. This includes Studio's
full refresh check before the instructions appear. The check runs once per
fullscreen launch, even when repeating trials. A fresh launch checks again.

Press Space to see four pictures and Space again to start. A plain background
gives way to a fixation cross and a short sequence of shapes. Each Start opens
PsychoPy. The question appeared about 6.3 seconds later on this machine.
Pages wait for your input. Selecting four pictures enables Submit. Press
Enter, rate your confidence from 1 to 5, then press Enter to finish. Escape cancels.

This launcher uses **dual fullscreen**. It resolves the checkout relative to
itself and uses its Python 3.11 engine environment, or the local developer
environment if the engine environment is absent. It creates its test condition
in a temporary folder each time. Closing or interrupting the demo discards the
trial. Run it again to start fresh. No hardware output or study files are needed.

## Run from source

Use a visible Windows desktop at 100% scaling on the primary display. The
comparison used Python 3.11 with Studio's engine and developer dependencies.
From the experimental checkout, choose the interpreter with PsychoPy installed.
On the trial machine the default developer environment lacks PsychoPy and the
engine environment has an older Studio wheel. Pin imports to this checkout.

```powershell
$python = '.tmp/trial/engine-311/Scripts/python.exe'
$env:PYTHONPATH = (Resolve-Path ./src).Path
& $python -B -m scripts.participant_probe.run dual --fullscreen
& $python -B -m scripts.participant_probe.run single --fullscreen
```

Both routes render Qt Quick pages in software and leave PsychoPy's native
OpenGL rendering intact. This keeps the comparison consistent and avoids
GPU driver locks on the temporary Qt profile during cleanup.

- **dual** uses a visible Qt Quick window. Each Start opens
  a native fullscreen PsychoPy window. Once its neutral background is ready,
  Qt hides for playback. Five neutral flips precede the normal warmup. On
  return, Qt covers the desktop while the probe closes the PsychoPy session.
  It checks that Windows destroyed the playback window before presenting the
  question and accepting answers. No Qt event loop runs in the stream.
- **single** captures QML pages and selected tile variants behind a preparation
  cover in a visible Qt Quick window. It closes that window before instructions.
  PsychoPy then presents the textures and maps participant presses to the
  captured layout. Only the eight selected tiles and Submit need alternative
  textures. This tests fixed screens, not live editing or animation.

Use the mouse or keyboard. Keys 1–8 toggle recognition choices. Escape or
fullscreen focus loss cancels with exit code 2. An idle input wait times out
after four minutes. Omit `--fullscreen` for the original decorated comparison
at 960 × 600, or use `--small` for 800 × 500. That dual route hides Qt during
playback. The windowed fixture skips the fullscreen refresh check and uses
12 warmup frames with no fixation.

For the fullscreen comparison, keep the foreground clear. If launched in
the background, activate the Qt Quick instruction window within four seconds.
The probe checks foreground ownership before accepting input and fails
explicitly if the window stays inactive. The first trial
matches the stream background. Subsequent trials alternate the matching slate
and contrasting navy page backgrounds, keeping the transition color constant.

```powershell
foreach ($mode in 'dual','single') {
    & $python -B -m scripts.participant_probe.run $mode --fullscreen --auto --alternate --repeat 20
    if ($LASTEXITCODE -ne 0) { throw "Probe failed for $mode" }
}
```

`--auto` supplies tokens after 80 ms per prompt. It attempts early submission,
revises a foil and tries an extra selection. It checks the four final IDs and
rating. It does not inject native input. Check actual clicks and key presses
separately. To interrupt at the start of the transfer or at the frame-zero
marker, add `--interrupt handoff` or `--interrupt stream` to a single fullscreen
`--auto` trial. The probe deliberately raises its own Qt window. Expect an
aborted record, then run a fresh trial without interruption to verify recovery.
Do not mix the interrupted trial with normal timing measurements.

For an independent draw check, run each route once with `--fullscreen --auto
--check-draws`. This diagnostic reads a central 192 × 192 pixel area of the
probe's own back buffer before each swap. It checks the blank, fixation,
stimulus and terminal fixation phases by pixel count. It cannot establish
physical presentation. Discard these runs when comparing timing.

To run the registered visible Qt tests without starting PsychoPy,
use a fresh PowerShell session in the checkout.

```powershell
$env:FPVS_ALLOW_QT_TESTS = '1'
$env:QSG_RENDER_LOOP = 'basic'
.venv/Scripts/python.exe -m pytest --disable-plugin-autoload -p pytest_timeout -q tests/gui/test_participant_probe.py
```

## Reading the output

Only lines beginning with `PROBE` are diagnostic JSON. Each launch uses a
temporary profile, a seeded run, Test Mode, ID 0, a foreground event keyboard,
and a clocked null backend. Fullscreen uses 240 warmup frames, including the
120-frame fixation lead-in, and 100 stimulus frames at a requested 60 Hz.
That is about 5.67 seconds, plus the handoff and terminal flip. No strict timing rejection,
physical trigger output, display calibration or installed acquisition is involved.
The fixture uses a fixed study and recognition order to isolate presentation.

- `preflight_ms` times Studio's launch checks before the first page.
  `measured_hz` is the one fullscreen refresh measurement, or null for a
  windowed run. Each trial's `hz` comes from recorded stimulus flip intervals.
  No new measurement runs when opening a playback window.
- `qml_ms`, `engine_ms`, `setup_ms` time page preparation, opening the engine,
  and attaching the surface including initial texture upload. They exclude
  imports, fixture generation and participant waits. When dual fullscreen defers
  opening, `engine_ms` is null. The trial's `open_ms` reports opening and
  attachment within `enter_ms` and `total_ms`. The trial's `close_ms` measures
  session shutdown and verification within the return time. Interactive live
  pages report the page index, selection count and whether the engine window
  is still open.
- `enter_ms` measures release of the study page through the focus check before
  calling the engine. `settle_ms` reports individual neutral flips within that
  time for dual fullscreen. `to_frame_zero_ms` starts at the same instant and includes
  engine preparation and warmup through the first null marker callback.
- `offset_ms` measures from PsychoPy's terminal flip stamp through the first
  recognition presentation. `return_ms` starts later, when the engine returns.
  `edits_ms` covers each recognition redraw. Qt waits for a frame swap signal
  and PsychoPy waits for flip return. These software milestones differ and
  neither establishes when pixels became visible.
- `total_ms` covers Start through the first presentation of recognition.
  `onset_ms` covers the last warmup flip to frame zero. `first_ms` covers the
  first stimulus interval. `warmup_over_25_ms` counts long warmup intervals.
- `frames`, `hz`, `max_ms` and `over_25_ms` describe the stream. The last field
  counts intervals longer than 1.5 nominal frames. `markers` records the
  frame and code pairs received by the null backend. `focus_misses` samples
  foreground ownership after each page and at both ends of playback.
  Fullscreen checks active window bounds, foreground ownership at the
  three null callbacks and Windows cursor visibility. Live fullscreen also
  verifies that Qt is hidden for playback and that the playback window is
  destroyed before recognition. Expect `cursor`
  to be true for pages, false during playback and free of mismatch entries.
  A finished run still requires review for anomalies. These are point samples.
  They cannot exclude a one-frame compositing artifact or establish physical timing.

The prototype deliberately exercises private engine interfaces in an isolated
script. Keep it out of participant launches and do not transfer its fixed
orders, display assumptions or diagnostic timing settings to acquisition.
