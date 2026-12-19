# Linux

The helper runs on a normal Linux desktop (X11) and on a headless server
(Xvfb + KVM). Window capture reads the emulator window from the X11 display.
Hinge still blocks in-device screenshots, so the host window is the only
source of pixels.

## Requirements

| Part | Why |
| --- | --- |
| X11 `DISPLAY`, or Xvfb | Capture uses `xwininfo` / `xdotool` and `import`, `mss`, `ffmpeg` or `xwd` |
| `/dev/kvm` | The Android emulator is too slow, and often unusable, without KVM |
| Android SDK emulator + platform-tools | Same Medium Phone API 35 Google Play AVD as Windows |
| Python 3.11+ and uv | `uv sync` installs the project on Linux, including pynput's X11 backend |

Wayland without XWayland or Xvfb is not supported. The tools stop with a
message that tells you to start an X11 session or `scripts/run-linux-headless.sh`.

## Desktop install

```bash
sudo apt update
sudo apt install -y qemu-kvm adb xvfb x11-utils xdotool ffmpeg imagemagick
# Android Studio, or the command-line SDK, with:
#   emulator, platform-tools, and a Google Play API 35 system image
```

Add your user to the `kvm` group, then log out and back in:

```bash
sudo usermod -aG kvm "$USER"
ls -l /dev/kvm
```

Create the AVD (Device Manager, or `avdmanager`):

- Hardware: **Medium Phone** (1080x2400)
- System image: **API 35**, **Google Play**
- Name: `Medium_Phone_API_35`

SDK lookup order: `HINGE_SDK_ROOT`, `ANDROID_SDK_ROOT`, `ANDROID_HOME`,
`~/Android/Sdk`.

```bash
pip install uv
uv sync
./run-hinge.sh
./run-hinge.sh --install    # first time
uv run python tools/ui.py
```

`./run-hinge.sh --status` prints OS, KVM, display, ADB and emulator health.

## Headless server

```bash
./scripts/run-linux-headless.sh
```

The script:

1. Checks `/dev/kvm`
2. Starts `Xvfb` on `:${HINGE_XVFB_DISPLAY:-99}` if that display is free
3. Boots the emulator on that virtual display
4. Serves the dashboard with `--no-browser`

Useful environment variables:

| Variable | Default | Meaning |
| --- | --- | --- |
| `HINGE_XVFB_DISPLAY` | `99` | Xvfb display number |
| `HINGE_XVFB_SCREEN` | `1280x2400x24` | Virtual screen size |
| `HINGE_DASHBOARD_HOST` | `127.0.0.1` | Bind address |
| `HINGE_DASHBOARD_PORT` | `8765` | Bind port |
| `HINGE_DASHBOARD_TOKEN` | unset | Required when the dashboard is not localhost-only |
| `HINGE_AVD` | `Medium_Phone_API_35` | AVD name |
| `ANDROID_HOME` / `HINGE_SDK_ROOT` | `~/Android/Sdk` | SDK location |

## systemd

Copy and edit the template:

```bash
sudo cp deploy/hinge-automation.service /etc/systemd/system/
sudoedit /etc/systemd/system/hinge-automation.service
sudo systemctl daemon-reload
sudo systemctl enable --now hinge-automation
```

Set `User`, `WorkingDirectory` and `ANDROID_HOME` for the machine. The unit
adds the `kvm` supplementary group.

## Remote dashboard over LAN or Tailscale

Keep the default bind on `127.0.0.1` when you can. To open the dashboard from
another machine:

```bash
export HINGE_DASHBOARD_HOST=0.0.0.0
export HINGE_DASHBOARD_TOKEN='choose-a-long-random-token'
uv run python tools/ui.py --host 0.0.0.0 --port 8765 --no-browser
```

Then browse to `http://<tailscale-or-lan-ip>:8765/` and enter the token.
Prefer Tailscale (or another private overlay) over exposing the port on the
public internet. The dashboard can start the emulator and the like loop, so
treat the token like a password.

Ask mode, the daily cap and Stop still apply. The dashboard never taps Rose,
Boost or subscription controls.

## Capture packages

Linux capture tries, in order: ImageMagick `import`, Python `mss`, `ffmpeg`
`x11grab`, then `xwd`. Install at least one of those plus `xwininfo`.
