# Qt Quick and PsychoPy handoff probe

This Windows source experiment exercises two ways to show the same participant
pages around one real Studio image stream. It does not modify the app, read a
study or create a visit. Use only synthetic inputs. See the
[Phase 1 decision and scope](../../docs/exec-plans/active/participant-screen-designer.md).

## Run

Use a visible Windows desktop at 100% scaling on the primary display. The
comparison used Python 3.11 with Studio's engine and developer dependencies.
From the experimental checkout, choose the interpreter with PsychoPy installed.
On the trial machine the default developer environment lacks PsychoPy and the
engine environment has an older Studio wheel. Pin imports to this checkout.

```powershell
$python = '.tmp/trial/engine-311/Scripts/python.exe'
$env:PYTHONPATH = (Resolve-Path ./src).Path
& $python -B -m scripts.participant_probe.run dual
& $python -B -m scripts.participant_probe.run single
```

- **dual** keeps the PsychoPy window open under the live Qt Quick window. It
  hides Qt before playback and requests focus for Qt on return.
- **single** captures QML pages and selected tile variants behind a preparation
  cover in a visible Qt Quick window. It closes that window before the session.
  PsychoPy then presents the textures and maps participant presses to the
  captured layout. Only the eight selected tiles and Submit need alternative
  textures. This tests fixed screens, not live editing or animation.

Use Space or click Begin. Remember the four pictures. Start the sequence
with Space or Start. After playback, select four pictures using clicks or
keys 1–8. Revise a selection, submit with Enter, choose confidence 1–5,
then finish with Enter. Escape cancels with exit code 2. An idle input wait
times out after four minutes. Add `--small` for 800 × 500 instead of 960 × 600.

For a balanced comparison, let each invocation finish before the next and
keep the desktop foreground clear throughout.

```powershell
foreach ($mode in 'dual','single','single','dual') {
    & $python -B -m scripts.participant_probe.run $mode --auto --repeat 5
    if ($LASTEXITCODE -ne 0) { throw "Probe failed for $mode" }
}
```

`--auto` supplies tokens after 80 ms per prompt. It attempts early submission,
revises a foil and tries an extra selection. It checks the four final IDs and
rating. It does not inject native input. Check actual clicks and key presses
separately. To run the registered visible Qt tests without starting PsychoPy,
use a fresh PowerShell session in the checkout.

```powershell
$env:FPVS_ALLOW_QT_TESTS = '1'
$env:QSG_RENDER_LOOP = 'basic'
.venv/Scripts/python.exe -m pytest --disable-plugin-autoload -p pytest_timeout -q tests/gui/test_participant_probe.py
```

## Reading the output

Only lines beginning with `PROBE` are diagnostic JSON. Each launch uses a
temporary profile, a seeded run, Test Mode, ID 0, a foreground event keyboard,
decorated windows and a clocked null backend. The run contains 100 frames at
a requested 60 Hz, preceded by 12 warmup frames. No strict timing rejection,
physical trigger output, display calibration or installed acquisition is involved.
The fixture uses a fixed study and recognition order to isolate presentation.

- `qml_ms`, `engine_ms`, `setup_ms` time page preparation, opening the engine,
  and attaching the surface including initial texture upload. They exclude
  imports, fixture generation and participant waits.
- `enter_ms` measures release of the study page through the focus check before
  calling the engine. `to_frame_zero_ms` starts at the same instant and includes
  engine preparation and warmup through the first null marker callback.
- `offset_ms` measures from PsychoPy's terminal flip stamp through the first
  recognition presentation. `return_ms` starts later, when the engine returns.
  `edits_ms` covers each recognition redraw. Qt waits for a frame swap signal
  and PsychoPy waits for flip return. These software milestones differ and
  neither establishes when pixels became visible.
- `frames`, `hz`, `max_ms` and `over_25_ms` describe the stream. The last field
  counts intervals longer than 1.5 nominal frames. `markers` records the
  frame and code pairs received by the null backend. `focus_misses` samples
  foreground ownership after each page and at both ends of playback. It does
  not monitor the desktop continuously.

The prototype deliberately exercises private engine interfaces in an isolated
script. Keep it out of participant launches and do not transfer its fixed
orders, display assumptions or diagnostic timing settings to acquisition.
