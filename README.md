<p align="center">
  <img src="docs/assets/header.gif" alt="hinge-automation" width="100%">
</p>

# hinge-automation

A Hinge helper that runs Hinge in the Android emulator on Windows, Linux or
macOS. It scrolls each profile the way a person would, picks a photo and sends
a like, with a comment from your own list, one written by a vision model, or
none. By default it asks you before every like; an auto mode likes on its own
up to a daily cap. Drive it from the terminal or from a web dashboard that
shows the phone screen live, including from a headless Linux host.

```text
> uv run python tools\hinge.py run --cap 5
scanning profile...
stopped here, 2 photo(s) on screen. like one? [y/n/q] y
comment: 'okay i need the story behind this photo' - enter to keep, type a new one, or - for none:
liking the on-screen photo: 'okay i need the story behind this photo'
sent (1/5 today), saved to C:\src\hinge-automation\people\2026-09-28_231502
scanning profile...
stopped here, 1 photo(s) on screen. like one? [y/n/q] q
```

> [!WARNING]
> Automating Hinge is against its Terms of Service and can get your account
> banned. Use this on your own account, at your own risk. This project is not
> affiliated with Hinge or Match Group. Read [docs/safety.md](docs/safety.md)
> first.

## Features

- **Two modes.** Ask mode stops on each profile for `y`, `n` or `q`. Auto mode
  (`--auto`) likes every profile it scans. Both stop at a daily cap (default 5)
  that holds across runs.
- **Final approval gate.** In ask mode, after the comment is chosen a final
  card shows the composed like (photo and comment) with **Approve like**,
  **Skip** and **Stop**. The like is only sent after an explicit approval.
- **Account settings in the dashboard.** Account label, market, daily cap,
  mode, comment source, vision provider and scroll depth are saved to
  `settings.json` on this machine and reloaded on every visit, so the next run
  starts with the same settings.
- **Three comment sources.** A random line from [`prompts.txt`](prompts.txt), a
  comment a vision model writes about the chosen photo (`--model`), or no
  comment (`--no-comment`). In ask mode you can keep, rewrite or drop each one.
- **Web dashboard.** `tools/ui.py` serves a management page with the live phone
  screen, host and emulator health, y/n/q keys, the comment editor, the run
  log, `prompts.txt`, and liked-profile history. Bind it to localhost by
  default, or to a LAN/Tailscale address with `HINGE_DASHBOARD_TOKEN`.
- **Human-like input.** Taps and swipes go to the emulator's touchscreen device
  with random pressure, contact size, curves and timing. Typing has
  per-character rhythm. See [docs/anti-bot.md](docs/anti-bot.md).
- **Reads the screen from outside the phone.** Hinge blocks in-device
  screenshots, so every image, including the one sent to the vision model, is
  taken from the emulator window on your desktop.
- **Never spends money.** Roses, Boosts and subscriptions are never tapped.
- **Stops instead of guessing.** Every step is checked against a fresh
  screenshot. On an unexpected screen it stops before the next tap.
- **Extras.** A hotkey that drafts an opener for the profile on screen, and an
  MCP server that keeps preferences, profiles and drafts for Claude.

## Supported setup

The tool finds buttons from pixels, so it is tuned to one setup:

- Windows 11, Linux (X11 or Xvfb) or macOS
- Android Studio emulator, **Medium Phone** (1080x2400), **API 35 Google Play** image
- Hinge 10.4.0, English, light theme
- Python 3.11+ with [uv](https://docs.astral.sh/uv/); Node.js 22.5+ for the MCP server
- For vision comments: the `claude` CLI signed in, or an Anthropic or OpenAI API key

Other screens or Hinge versions may need re-tuning. See
[docs/getting-started.md](docs/getting-started.md).

## Quick start

```bash
git clone https://github.com/CandyButcher27/hinge-automation.git
cd hinge-automation
pip install uv
uv sync
cp .env.example .env     # optional: pick the vision model provider
```

Windows:

```powershell
.\run-hinge.ps1            # boot the emulator (create the AVD in Android Studio first)
.\run-hinge.ps1 -Install   # first time: install Hinge from the Play Store, then sign in
uv run python tools\ui.py  # opens the web dashboard
```

Linux or macOS:

```bash
./run-hinge.sh             # boot the emulator
./run-hinge.sh --install   # first time: open the Play Store page for Hinge
uv run python tools/ui.py  # opens the web dashboard
```

Headless Linux (Xvfb + KVM):

```bash
./scripts/run-linux-headless.sh
```

Keep the emulator window open (it may sit behind other windows, but not minimized).
Full steps are in [docs/getting-started.md](docs/getting-started.md),
[docs/linux.md](docs/linux.md) and [docs/macos.md](docs/macos.md).

## Usage

```bash
uv run python tools/hinge.py run                      # ask mode, comment from prompts.txt
uv run python tools/hinge.py run --model              # comment written by a vision model
uv run python tools/hinge.py run --no-comment         # like without a message
uv run python tools/hinge.py run --auto --cap 3       # like without asking, at most 3 today
uv run python tools/hinge.py run --full               # scan the whole profile first
uv run python tools/ui.py                             # the same, from the dashboard
```

Each sent like saves the profile frames and a short record under `people/`,
which is gitignored. Details: [docs/usage.md](docs/usage.md).

## Repository layout

```
.
├── tools/              hinge.py (emulator driver), ui.py + ui.html (dashboard), launcher.py
├── capture/            vision model calls, cross-platform window capture, opener hotkey
├── dating-assistant/   MCP server (TypeScript) over the shared SQLite database
├── docs/               documentation
├── scripts/            headless Linux runner
├── deploy/             systemd unit template
├── pixi/               static landing page (index.html)
├── prompts.txt         your comment list
├── .env.example        provider, API keys, model and emulator settings
├── run-hinge.ps1       Windows emulator launcher
├── run-hinge.sh        Linux and macOS emulator launcher
└── people/             local records of sent likes (gitignored)
```

## Documentation

| Page | Contents |
| --- | --- |
| [Getting started](docs/getting-started.md) | Supported setup, install, first run |
| [Linux](docs/linux.md) | X11, KVM, Xvfb headless capture, systemd, remote dashboard |
| [macOS](docs/macos.md) | Android SDK, Screen Recording permission, launcher |
| [Usage](docs/usage.md) | Modes, comment sources, the dashboard, records |
| [Safety](docs/safety.md) | What the tool will and will not do; other people's data |
| [Anti-bot measures](docs/anti-bot.md) | How input and pacing are made human-like, and their limits |
| [Architecture](docs/architecture.md) | Screen reading, button detection, input path |
| [Capture tool](docs/capture.md) | Opener hotkey |
| [MCP server](docs/mcp-server.md) | Claude tools for profiles, preferences and drafts |
| [Troubleshooting](docs/troubleshooting.md) | Error messages and emulator fixes |
| [Contributing](docs/contributing.md) | Tests, rules, re-tuning after a Hinge update |

## Tests

```bash
uv run pytest capture tools
cd dating-assistant && npm test
```

No test touches the network, a model or the emulator.

## License

[MIT](LICENSE)
