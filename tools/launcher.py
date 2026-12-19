"""Cross-platform emulator launcher and host health helpers."""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "capture"))

from desktop import current_os, linux_session_kind  # noqa: E402
from hinge_capture import load_env  # noqa: E402

load_env(ROOT / ".env")

DEFAULT_AVD = os.environ.get("HINGE_AVD", "Medium_Phone_API_35")
DEFAULT_WINDOW = os.environ.get("HINGE_WINDOW", "Medium_Phone")
DEFAULT_HOTKEY = "<ctrl>+<alt>+h"
EMULATOR_FLAGS = ["-gpu", "swiftshader_indirect", "-no-snapshot-save", "-no-boot-anim"]


def python_bin() -> Path:
    if current_os() == "windows":
        candidate = ROOT / ".venv" / "Scripts" / "python.exe"
    else:
        candidate = ROOT / ".venv" / "bin" / "python"
    return candidate if candidate.exists() else Path(sys.executable)


def sdk_candidates(os_name: str | None = None, env: dict[str, str] | None = None) -> list[Path]:
    env = os.environ if env is None else env
    os_name = current_os() if os_name is None else os_name
    found: list[Path] = []
    for key in ("HINGE_SDK_ROOT", "ANDROID_SDK_ROOT", "ANDROID_HOME"):
        value = (env.get(key) or "").strip()
        if value:
            found.append(Path(value))
    home = Path(env.get("HOME") or env.get("USERPROFILE") or Path.home())
    if os_name == "windows":
        local = env.get("LOCALAPPDATA")
        if local:
            found.append(Path(local) / "Android" / "Sdk")
        found.append(home / "AppData" / "Local" / "Android" / "Sdk")
    elif os_name == "macos":
        found.append(home / "Library" / "Android" / "sdk")
    else:
        found.extend([home / "Android" / "Sdk", home / "Android" / "sdk", Path("/opt/android-sdk")])
    unique: list[Path] = []
    for path in found:
        if path not in unique:
            unique.append(path)
    return unique


def find_sdk(sdk_root: str | Path | None = None, os_name: str | None = None, env: dict[str, str] | None = None) -> Path:
    if sdk_root:
        path = Path(sdk_root)
        if path.exists():
            return path
        raise FileNotFoundError(f"Android SDK not found: {path}")
    for path in sdk_candidates(os_name, env):
        if path.exists():
            return path
    tried = ", ".join(str(p) for p in sdk_candidates(os_name, env))
    raise FileNotFoundError(
        "Android SDK not found. Set ANDROID_HOME or HINGE_SDK_ROOT. "
        f"Tried: {tried}"
    )


def tool_name(name: str, os_name: str | None = None) -> str:
    os_name = current_os() if os_name is None else os_name
    if os_name == "windows" and not name.endswith(".exe"):
        return f"{name}.exe"
    return name


def find_adb(sdk: Path | None = None, os_name: str | None = None) -> Path:
    os_name = current_os() if os_name is None else os_name
    names = [tool_name("adb", os_name), "adb"]
    search: list[Path] = []
    if sdk:
        search.append(sdk / "platform-tools")
    which = shutil.which("adb") or shutil.which("adb.exe")
    if which:
        return Path(which)
    for folder in search:
        for name in names:
            candidate = folder / name
            if candidate.exists():
                return candidate
    raise FileNotFoundError("adb not found. Install Android SDK platform-tools.")


def find_emulator(sdk: Path | None = None, os_name: str | None = None) -> Path:
    os_name = current_os() if os_name is None else os_name
    names = [tool_name("emulator", os_name), "emulator"]
    if sdk:
        for name in names:
            candidate = sdk / "emulator" / name
            if candidate.exists():
                return candidate
    which = shutil.which("emulator") or shutil.which("emulator.exe")
    if which:
        return Path(which)
    raise FileNotFoundError("emulator not found. Install the Android Emulator package.")


def avd_home(env: dict[str, str] | None = None) -> Path:
    env = os.environ if env is None else env
    if env.get("ANDROID_AVD_HOME"):
        return Path(env["ANDROID_AVD_HOME"])
    home = Path(env.get("HOME") or env.get("USERPROFILE") or Path.home())
    return home / ".android" / "avd"


def list_avds(home: Path | None = None) -> list[str]:
    folder = avd_home() if home is None else home
    if not folder.exists():
        return []
    return sorted(p.stem for p in folder.glob("*.ini"))


def kvm_status(path: Path | None = None) -> dict:
    device = Path("/dev/kvm") if path is None else path
    if current_os() != "linux" and path is None:
        return {"ok": True, "required": False, "detail": "KVM is a Linux requirement"}
    if not device.exists():
        return {"ok": False, "required": True, "detail": f"{device} is missing. Enable virtualization and load kvm."}
    readable = os.access(device, os.R_OK | os.W_OK)
    if not readable:
        return {"ok": False, "required": True, "detail": f"{device} exists but is not readable/writable by this user. Add the user to the kvm group."}
    return {"ok": True, "required": True, "detail": str(device)}


def display_status(env: dict[str, str] | None = None) -> dict:
    env = os.environ if env is None else env
    os_name = current_os()
    if os_name == "windows":
        return {"ok": True, "kind": "win32", "detail": "Win32 desktop"}
    if os_name == "macos":
        return {"ok": True, "kind": "quartz", "detail": "macOS window server"}
    kind = linux_session_kind(env)
    display = (env.get("DISPLAY") or "").strip()
    if kind == "x11":
        xvfb = display.startswith(":") and shutil.which("xdpyinfo") is not None
        detail = f"X11 DISPLAY={display}"
        if xvfb:
            probe = subprocess.run(["xdpyinfo", "-display", display], capture_output=True)
            if probe.returncode != 0:
                return {"ok": False, "kind": "x11", "detail": f"DISPLAY={display} is set but the X server did not respond"}
        return {"ok": True, "kind": "x11", "detail": detail}
    if kind == "wayland":
        return {"ok": False, "kind": "wayland", "detail": "Wayland without X11. Use an X11 session or Xvfb."}
    return {"ok": False, "kind": "none", "detail": "DISPLAY is not set"}


def adb_devices(adb: Path | None = None) -> list[str]:
    binary = adb or find_adb()
    run = subprocess.run([str(binary), "devices"], capture_output=True, text=True)
    devices = []
    for line in run.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device" and parts[0].startswith("emulator-"):
            devices.append(parts[0])
    return devices


def emulator_running(adb: Path | None = None) -> bool:
    try:
        return bool(adb_devices(adb))
    except FileNotFoundError:
        return False


def wait_boot(adb: Path, timeout_s: int = 900) -> None:
    subprocess.run([str(adb), "wait-for-device"], capture_output=True)
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        run = subprocess.run([str(adb), "shell", "getprop", "sys.boot_completed"], capture_output=True, text=True)
        if run.stdout.strip() == "1":
            return
        time.sleep(5)
    raise TimeoutError("emulator did not finish booting")


def start_emulator(
    avd: str = DEFAULT_AVD,
    sdk_root: str | Path | None = None,
    extra_args: list[str] | None = None,
    wait: bool = True,
) -> dict:
    sdk = find_sdk(sdk_root)
    adb = find_adb(sdk)
    emulator = find_emulator(sdk)
    subprocess.run([str(adb), "start-server"], capture_output=True)
    if emulator_running(adb):
        return {"ok": True, "started": False, "detail": "emulator already running"}
    available = list_avds()
    if avd not in available:
        listed = ", ".join(available) or "(none)"
        raise FileNotFoundError(f"AVD {avd!r} not found. Available: {listed}")
    cmd = [str(emulator), "-avd", avd, *EMULATOR_FLAGS, *(extra_args or [])]
    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    if wait:
        wait_boot(adb)
    return {"ok": True, "started": True, "detail": f"started {avd}"}


def stop_emulator(sdk_root: str | Path | None = None) -> dict:
    sdk = find_sdk(sdk_root)
    adb = find_adb(sdk)
    if not emulator_running(adb):
        return {"ok": True, "stopped": False, "detail": "emulator was not running"}
    subprocess.run([str(adb), "emu", "kill"], capture_output=True)
    for _ in range(30):
        if not emulator_running(adb):
            return {"ok": True, "stopped": True, "detail": "emulator stopped"}
        time.sleep(1)
    return {"ok": False, "stopped": False, "detail": "emulator did not stop"}


def restart_emulator(avd: str = DEFAULT_AVD, sdk_root: str | Path | None = None) -> dict:
    stop_emulator(sdk_root)
    return start_emulator(avd, sdk_root, wait=True)


def install_hinge(sdk_root: str | Path | None = None) -> dict:
    sdk = find_sdk(sdk_root)
    adb = find_adb(sdk)
    listed = subprocess.run([str(adb), "shell", "pm", "list", "packages"], capture_output=True, text=True)
    if "co.hinge.app" in listed.stdout:
        return {"ok": True, "installed": True, "detail": "Hinge is already installed"}
    subprocess.run(
        [str(adb), "shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", "market://details?id=co.hinge.app"],
        capture_output=True,
    )
    return {"ok": True, "installed": False, "detail": "opened the Play Store page for Hinge"}


def host_status(sdk_root: str | Path | None = None) -> dict:
    os_name = current_os()
    sdk = None
    adb_path = None
    emulator_path = None
    sdk_error = None
    try:
        sdk = find_sdk(sdk_root)
        adb_path = str(find_adb(sdk, os_name))
        emulator_path = str(find_emulator(sdk, os_name))
    except FileNotFoundError as exc:
        sdk_error = str(exc)
    devices = []
    adb_ok = False
    if adb_path:
        try:
            devices = adb_devices(Path(adb_path))
            adb_ok = True
        except Exception as exc:
            sdk_error = str(exc)
    display = display_status()
    kvm = kvm_status()
    window_ok = False
    window_detail = "not checked"
    try:
        from desktop import window_region
        from hinge import WINDOW, PORT

        window_region(f"{WINDOW}:{PORT}")
        window_ok = True
        window_detail = f"{WINDOW}:{PORT}"
    except Exception as exc:
        window_detail = str(exc)
    return {
        "os": os_name,
        "platform": sys.platform,
        "sdk": str(sdk) if sdk else None,
        "sdk_error": sdk_error,
        "adb": {"ok": adb_ok, "path": adb_path, "devices": devices},
        "emulator": {
            "ok": bool(devices),
            "path": emulator_path,
            "running": bool(devices),
            "avds": list_avds(),
        },
        "kvm": kvm,
        "display": display,
        "window": {"ok": window_ok, "detail": window_detail},
        "python": sys.version.split()[0],
    }


def ensure_venv() -> Path:
    py = python_bin()
    venv_py = ROOT / (".venv/Scripts/python.exe" if current_os() == "windows" else ".venv/bin/python")
    if venv_py.exists():
        return venv_py
    uv = shutil.which("uv")
    if not uv:
        raise FileNotFoundError("uv not found. Install it with: pip install uv")
    subprocess.run([uv, "sync", "--quiet", "--project", str(ROOT)], check=True)
    return python_bin()


def run_capture(window: str, hotkey: str, once: bool) -> int:
    py = ensure_venv()
    cap = ROOT / "capture" / "hinge_capture.py"
    cmd = [str(py), str(cap), "--window", window]
    if once:
        cmd.append("--once")
    else:
        cmd.extend(["--hotkey", hotkey])
        print(f"listening for {hotkey} - capturing the {window!r} window. Ctrl+C to stop.")
    return subprocess.call(cmd)


def run_dashboard(host: str, port: int, no_browser: bool) -> int:
    py = ensure_venv()
    cmd = [str(py), str(ROOT / "tools" / "ui.py"), "--host", host, "--port", str(port)]
    if no_browser:
        cmd.append("--no-browser")
    return subprocess.call(cmd)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Boot the Android emulator and optional dashboard.")
    parser.add_argument("--install", action="store_true", help="open the Play Store page for Hinge")
    parser.add_argument("--capture", action="store_true", help="start the opener hotkey")
    parser.add_argument("--once", action="store_true", help="single capture, then exit")
    parser.add_argument("--dashboard", action="store_true", help="start the web management dashboard")
    parser.add_argument("--avd", default=DEFAULT_AVD)
    parser.add_argument("--window", default=DEFAULT_WINDOW)
    parser.add_argument("--hotkey", default=DEFAULT_HOTKEY)
    parser.add_argument("--sdk-root", default=os.environ.get("HINGE_SDK_ROOT") or os.environ.get("ANDROID_HOME"))
    parser.add_argument("--host", default=os.environ.get("HINGE_DASHBOARD_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("HINGE_DASHBOARD_PORT", "8765")))
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--status", action="store_true", help="print host health and exit")
    args = parser.parse_args(argv)

    if args.status:
        import json

        print(json.dumps(host_status(args.sdk_root), indent=2))
        return 0

    start_emulator(args.avd, args.sdk_root, wait=True)
    print("emulator ready.")

    if args.install:
        result = install_hinge(args.sdk_root)
        print(result["detail"])
        return 0
    if args.capture or args.once:
        return run_capture(args.window, args.hotkey, args.once)
    if args.dashboard:
        return run_dashboard(args.host, args.port, args.no_browser)

    launcher = ".\\run-hinge.ps1" if current_os() == "windows" else "./run-hinge.sh"
    print(
        f"""
Hinge runs inside the emulator on this machine.

Next steps:
  - first time:  {launcher} --install
  - dashboard:   {launcher} --dashboard
  - capture:     {launcher} --capture
  - one shot:    {launcher} --once
"""
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
