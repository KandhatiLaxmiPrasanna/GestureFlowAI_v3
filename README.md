# GestureFlow AI v3

Hands-free browsing with your webcam, designed so your hand can **rest**: only your fingers move.

## The gestures (only these)
**Scroll mode (default)**
| Gesture | Action |
|---|---|
| ☝ Index finger **straight → folded** (hand stays still) | Scroll **down** |
| ☝ Index finger **folded → straight** | Scroll **up** |
| ✌ Peace sign, then move hand **left / right** | Scroll left / right |
| ✊ **Hold** a fist ~1.5 s | Pause video |
| ✋ Open palm | Resume video |
| 👍 **Hold** thumbs-up 1 s | Switch to Cursor mode |

**Cursor mode** (for clicking and typing): ☝ point = move cursor · 🤏 pinch = click (only right after pointing, release before the next click) · 👍 hold 1 s = back to Scroll mode.

The dashboard shows the current mode in big letters, flashes the action it recognised ("SCROLL DOWN ↓") on the camera and page, and ticks each gesture tile the first time you perform it.
Tip: rest your elbow on an armrest or pillow; a folded index finger is also a fist shape, so quick folds scroll and only a *held* fist pauses (change the hold time in Settings).

## Architecture
Local Python service (`app.py`, 127.0.0.1:5173) does camera, MediaPipe, gesture logic and optional PyAutoGUI control; the web page is the control panel.
A web page alone cannot control other tabs or the real mouse, which is why the Python part exists.
- **Safe mode** (default): gestures only drive this page. Nothing is sent to Windows.
- **Desktop Control**: after you confirm a dialog, gestures scroll / click / press play-pause in whatever window is focused.

```
gestureflow/gestures.py  gesture recognition + state machine   gestureflow/engine.py   camera + MediaPipe thread
gestureflow/actions.py   whitelisted actions, PyAutoGUI        gestureflow/config.py   settings + validation
gestureflow/filters.py   One Euro smoothing                    static/index.html       dashboard (light, no heavy effects)
```

## Install / run (Windows)
1. Python 3.11 (64-bit): `py install 3.11` or `winget install -e --id Python.Python.3.11`. Your other Python stays untouched.
2. Double-click **setup.bat** once (or: `py -3.11 -m venv .venv` then `.venv\Scripts\python.exe -m pip install -r requirements.txt`).
3. Double-click **start.bat** (or `.venv\Scripts\python.exe app.py`), open http://127.0.0.1:5173, press START TRACKING.
If you already have a working `.venv` from the old version, copy this project's files over the old folder and keep the `.venv`; requirements are unchanged.
For YouTube / Instagram: click **Enable Desktop Control**, then click the video page so it has focus.

**Stop:** `Esc`, the red button, or push your real mouse into the top-left screen corner.

## Security
Binds to 127.0.0.1; checks Host, Origin and a per-launch token on every POST; whitelisted actions only (no shell, no arbitrary keys); typing limited to 200 printable chars; URLs must be https://. Video is processed in memory and shown only in your own tab, never saved or sent. Desktop Control needs your confirmation each launch. Log: `gestureflow.log` (no images).

## Tests
`run_tests.bat` or `python -m pytest -q`: 40 camera-free tests (gesture recognition incl. rotation/scale, finger swing, pause/resume, mode switch, click rules, cursor freeze, sideways move, tracking loss, settings, executor safety, URL checks).
Manual checklist (needs camera): start/stop; deny permission; unplug camera (expect "Camera disconnected"); each tile ticks; swing up/down in the practice area; pause/resume on a YouTube tab with Desktop Control; Esc.

## Troubleshooting
- **Camera won't open**: close Zoom/Teams/Camera app; Windows Settings > Privacy > Camera; try `camera_index` 1 in `settings.json`.
- **Swing not detected**: keep middle, ring and pinky curled; keep your hand fully in view with good front light; watch the "finger: STRAIGHT / FOLDED" chip.
- **Pauses by accident**: raise "Fist pause hold". **Scrolls wrong way**: tick "Phone-style direction".
- **ModuleNotFoundError**: a file is missing from `gestureflow\` (needs `__init__.py actions.py config.py engine.py filters.py gestures.py`).
- **Port 5173 busy**: close the other window. Details: `gestureflow.log`.

## Known limits / unverified
- Verified here: gesture logic on synthetic hands, settings, API guards (40 tests + server smoke test).
- **NOT verified** (no webcam / Windows / internet in my build environment): pip install of pinned versions, live MediaPipe tracking and thresholds on your real hand, PyAutoGUI incl. sideways scroll, the dashboard in a browser, all YouTube/Instagram behaviour. Expect to tune sliders.
- Pause and resume both send the `k` key (toggle); if you pause/resume by hand the two can get out of sync. Instagram may ignore `k`.
- Removed from earlier versions to keep things clear: gesture-remapping panel, palm swipes, two-finger/horn scroll styles. Not implemented: two-hand gestures, cursor acceleration.
- Instagram has no stable search URL: Enter opens the hashtag page; for account search use Desktop Control + click its search box + "Type into active window".
