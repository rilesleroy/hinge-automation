# macOS

The helper runs on macOS with the Android Studio emulator. Window lookup uses
CoreGraphics (Quartz) when available, with an AppleScript fallback. Screenshots
use `screencapture -l <window_id>`.

## Requirements

- macOS with the Android emulator
- Android Studio SDK at `~/Library/Android/sdk`, or `ANDROID_HOME`
- Screen Recording permission for Terminal, iTerm, or whichever app launches Python
- Accessibility permission if you use the opener hotkey

## Setup

```bash
pip install uv
uv sync
./run-hinge.sh
./run-hinge.sh --install
uv run python tools/ui.py
```

Create the same AVD as on Windows: **Medium Phone**, **API 35 Google Play**,
named `Medium_Phone_API_35`.

## Screen Recording permission

The screen is read from the emulator window with `screencapture`, which needs
**Screen Recording** for the app that started Python (Terminal, Cursor, iTerm,
Hermes). If that permission is missing, `screencapture` fails and the tool
automatically falls back to `adb exec-out screencap -p`, which reads the frame
from the emulator itself and needs no macOS permission at all. Set
`HINGE_CAPTURE=adb` to skip the window capture entirely.

If you do want window capture:

1. Open **System Settings → Privacy & Security → Screen Recording**
2. Enable the app that started Python
3. Quit and reopen that app
4. Run the dashboard or `uv run python tools/hinge.py shot` again

## Hotkeys

The opener hotkey uses pynput. macOS also needs **Accessibility** and
**Input Monitoring**. If those are missing, `--once` still works.

## Dashboard

The dashboard binds to `127.0.0.1` by default. For another machine on your
LAN or Tailscale network, set `HINGE_DASHBOARD_TOKEN` and pass `--host`.
See [linux.md](linux.md) for the same remote-access notes.
