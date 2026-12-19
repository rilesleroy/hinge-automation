#!/usr/bin/env bash
# Start Xvfb, the Android emulator, and the web dashboard on a headless Linux host.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

DISPLAY_NUM="${HINGE_XVFB_DISPLAY:-99}"
export DISPLAY=":${DISPLAY_NUM}"
SCREEN="${HINGE_XVFB_SCREEN:-1280x2400x24}"
HOST="${HINGE_DASHBOARD_HOST:-127.0.0.1}"
PORT="${HINGE_DASHBOARD_PORT:-8765}"
AVD="${HINGE_AVD:-Medium_Phone_API_35}"
SDK_ROOT="${HINGE_SDK_ROOT:-${ANDROID_HOME:-${ANDROID_SDK_ROOT:-$HOME/Android/Sdk}}}"

fail() { echo "ERROR: $*" >&2; exit 1; }

if [[ ! -e /dev/kvm ]]; then
  fail "/dev/kvm is missing. Enable CPU virtualization and install qemu-kvm."
fi
if [[ ! -r /dev/kvm || ! -w /dev/kvm ]]; then
  fail "/dev/kvm is not accessible. Add this user to the kvm group and re-login."
fi
command -v Xvfb >/dev/null 2>&1 || fail "Xvfb not found. Install xvfb."
command -v uv >/dev/null 2>&1 || fail "uv not found. Install it with: pip install uv"

if [[ ! -x "$ROOT/.venv/bin/python" ]]; then
  uv sync --quiet --project "$ROOT"
fi

XVFB_PID=""
EMU_PID=""
cleanup() {
  if [[ -n "${EMU_PID}" ]] && kill -0 "$EMU_PID" 2>/dev/null; then
    "$SDK_ROOT/platform-tools/adb" emu kill >/dev/null 2>&1 || true
  fi
  if [[ -n "${XVFB_PID}" ]] && kill -0 "$XVFB_PID" 2>/dev/null; then
    kill "$XVFB_PID" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT INT TERM

if ! xdpyinfo -display "$DISPLAY" >/dev/null 2>&1; then
  echo "starting Xvfb on $DISPLAY ($SCREEN)..."
  Xvfb "$DISPLAY" -screen 0 "$SCREEN" -ac +extension GLX +render -noreset &
  XVFB_PID=$!
  for _ in $(seq 1 50); do
    if xdpyinfo -display "$DISPLAY" >/dev/null 2>&1; then
      break
    fi
    sleep 0.1
  done
  xdpyinfo -display "$DISPLAY" >/dev/null 2>&1 || fail "Xvfb did not start on $DISPLAY"
else
  echo "using existing X server on $DISPLAY"
fi

ADB="$SDK_ROOT/platform-tools/adb"
EMULATOR="$SDK_ROOT/emulator/emulator"
[[ -x "$ADB" ]] || fail "adb not found at $ADB (set ANDROID_HOME or HINGE_SDK_ROOT)"
[[ -x "$EMULATOR" ]] || fail "emulator not found at $EMULATOR"

"$ADB" start-server >/dev/null 2>&1 || true
if ! "$ADB" devices | grep -qE 'emulator-[0-9]+[[:space:]]+device'; then
  if [[ ! -f "$HOME/.android/avd/${AVD}.ini" ]]; then
    echo "AVD '$AVD' not found. Available:"
    ls "$HOME/.android/avd/"*.ini 2>/dev/null | xargs -n1 basename | sed 's/\.ini$//;s/^/  /' || true
    fail "create the Medium Phone API 35 AVD first"
  fi
  echo "starting emulator '$AVD' on $DISPLAY..."
  "$EMULATOR" -avd "$AVD" -gpu swiftshader_indirect -no-snapshot-save -no-boot-anim -no-audio &
  EMU_PID=$!
  "$ADB" wait-for-device
  for _ in $(seq 1 180); do
    booted="$("$ADB" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')"
    if [[ "$booted" == "1" ]]; then
      echo "emulator booted."
      break
    fi
    sleep 5
  done
  booted="$("$ADB" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')"
  [[ "$booted" == "1" ]] || fail "emulator did not finish booting"
else
  echo "emulator already running."
fi

if [[ "$HOST" != "127.0.0.1" && "$HOST" != "localhost" && -z "${HINGE_DASHBOARD_TOKEN:-}" ]]; then
  echo "WARNING: dashboard host is $HOST and HINGE_DASHBOARD_TOKEN is not set." >&2
fi

echo "dashboard: http://${HOST}:${PORT}/"
exec "$ROOT/.venv/bin/python" "$ROOT/tools/ui.py" --host "$HOST" --port "$PORT" --no-browser
