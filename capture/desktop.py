"""Pluggable desktop window capture for Windows, Linux (X11/Xvfb) and macOS."""
from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

WAYLAND_HINT = (
    "this session is Wayland without an X11 DISPLAY. Window capture needs X11 or Xvfb. "
    "Log into an X11 session, start XWayland, or run scripts/run-linux-headless.sh "
    "which starts a virtual X11 display."
)
MACOS_SCREEN_HINT = (
    "macOS blocked the screenshot. Open System Settings > Privacy & Security > "
    "Screen Recording, enable Terminal (or the app that launched Python), then retry."
)


def current_os(platform: str | None = None) -> str:
    value = sys.platform if platform is None else platform
    if value == "win32":
        return "windows"
    if value == "darwin":
        return "macos"
    if value.startswith("linux"):
        return "linux"
    return value


def linux_session_kind(env: dict[str, str] | None = None) -> str:
    env = os.environ if env is None else env
    display = (env.get("DISPLAY") or "").strip()
    wayland = (env.get("WAYLAND_DISPLAY") or "").strip()
    session = (env.get("XDG_SESSION_TYPE") or "").strip().lower()
    if display:
        return "x11"
    if wayland or session == "wayland":
        return "wayland"
    return "none"


def require_linux_x11(env: dict[str, str] | None = None) -> None:
    kind = linux_session_kind(env)
    if kind == "x11":
        return
    if kind == "wayland":
        raise RuntimeError(WAYLAND_HINT)
    raise RuntimeError(
        "DISPLAY is not set. Start an X11 session or Xvfb "
        "(scripts/run-linux-headless.sh) before capturing the emulator window."
    )


def _run(cmd: list[str], timeout: float = 8) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, timeout=timeout)


def _png_from_image_bytes(data: bytes) -> bytes:
    from PIL import Image

    img = Image.open(io.BytesIO(data)).convert("RGB")
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def _looks_like_png(data: bytes) -> bool:
    return data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) > 32


# --- Windows -----------------------------------------------------------------

def _win32_user32():
    import ctypes

    user32 = ctypes.windll.user32
    user32.SetProcessDPIAware()
    return ctypes, user32


def windows_list_window_titles() -> list[str]:
    ctypes, user32 = _win32_user32()
    from ctypes import wintypes

    titles: list[str] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        length = user32.GetWindowTextLengthW(hwnd)
        if user32.IsWindowVisible(hwnd) and length:
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            titles.append(buf.value)
        return True

    user32.EnumWindows(visit, 0)
    return titles


def windows_find_hwnd(title: str, exact: bool = False):
    ctypes, user32 = _win32_user32()
    from ctypes import wintypes

    if exact:
        user32.FindWindowW.restype = wintypes.HWND
        hwnd = user32.FindWindowW(None, title)
        if hwnd:
            return hwnd, title

    matches: list[tuple[int, str]] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if not length:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        name = buf.value
        if exact:
            hit = name == title
        else:
            hit = title.lower() in name.lower()
        if hit:
            matches.append((hwnd, name))
        return True

    user32.EnumWindows(visit, 0)
    if not matches:
        raise RuntimeError(f"no visible window matching {title!r} - is the emulator running?")
    return matches[0]


def windows_window_region(title: str) -> tuple[int, int, int, int]:
    ctypes, user32 = _win32_user32()
    from ctypes import wintypes

    hwnd, found = windows_find_hwnd(title)
    rect = wintypes.RECT()
    origin = wintypes.POINT(0, 0)
    user32.GetClientRect(hwnd, ctypes.byref(rect))
    user32.ClientToScreen(hwnd, ctypes.byref(origin))
    if rect.right < 50 or rect.bottom < 50:
        raise RuntimeError(f"window {found!r} is {rect.right}x{rect.bottom} - minimized?")
    return (origin.x, origin.y, rect.right, rect.bottom)


def windows_window_png(title: str) -> bytes:
    import ctypes
    from ctypes import wintypes

    from PIL import Image

    u32, gdi = ctypes.windll.user32, ctypes.windll.gdi32
    u32.SetProcessDPIAware()
    u32.FindWindowW.restype = wintypes.HWND
    u32.GetDC.restype = wintypes.HDC
    u32.GetDC.argtypes = [wintypes.HWND]
    u32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    u32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
    gdi.CreateCompatibleDC.restype = wintypes.HDC
    gdi.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    gdi.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    gdi.SelectObject.restype = wintypes.HGDIOBJ
    gdi.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi.GetDIBits.argtypes = [
        wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
        ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT,
    ]
    gdi.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi.DeleteDC.argtypes = [wintypes.HDC]

    try:
        hwnd, found = windows_find_hwnd(title, exact=True)
    except RuntimeError:
        hwnd, found = windows_find_hwnd(title, exact=False)
    rect = wintypes.RECT()
    u32.GetClientRect(hwnd, ctypes.byref(rect))
    w, h = rect.right, rect.bottom
    if w < 50 or h < 50:
        raise RuntimeError(f"window {found!r} is {w}x{h} - minimized?")
    hdc = u32.GetDC(hwnd)
    mdc = gdi.CreateCompatibleDC(hdc)
    bmp = gdi.CreateCompatibleBitmap(hdc, w, h)
    try:
        gdi.SelectObject(mdc, bmp)
        if not u32.PrintWindow(hwnd, mdc, 3):
            raise RuntimeError(f"could not capture window {found!r}")
        header = (ctypes.c_uint32 * 10)(40, w, (-h) & 0xFFFFFFFF, 1 | (32 << 16), 0, 0, 0, 0, 0, 0)
        buf = ctypes.create_string_buffer(w * h * 4)
        gdi.GetDIBits(mdc, bmp, 0, h, buf, header, 0)
    finally:
        gdi.DeleteObject(bmp)
        gdi.DeleteDC(mdc)
        u32.ReleaseDC(hwnd, hdc)
    out = io.BytesIO()
    Image.frombuffer("RGBA", (w, h), buf, "raw", "BGRA", 0, 1).convert("RGB").save(out, "PNG")
    return out.getvalue()


def windows_to_clipboard(text: str) -> None:
    import ctypes
    from ctypes import wintypes

    u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
    k32.GlobalAlloc.restype = wintypes.HGLOBAL
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    k32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    u32.SetClipboardData.restype = wintypes.HANDLE
    u32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]

    data = text.encode("utf-16-le") + b"\x00\x00"
    handle = k32.GlobalAlloc(0x2000, len(data))
    ctypes.memmove(k32.GlobalLock(handle), data, len(data))
    k32.GlobalUnlock(handle)
    if not u32.OpenClipboard(None):
        raise RuntimeError("could not open the clipboard - another app is holding it")
    try:
        u32.EmptyClipboard()
        u32.SetClipboardData(13, handle)
    finally:
        u32.CloseClipboard()


# --- Linux -------------------------------------------------------------------

_XWININFO_NAME = re.compile(r'(0x[0-9a-fA-F]+)\s+"([^"]*)"')
_XWININFO_GEOM = {
    "x": re.compile(r"Absolute upper-left X:\s+(-?\d+)"),
    "y": re.compile(r"Absolute upper-left Y:\s+(-?\d+)"),
    "w": re.compile(r"Width:\s+(\d+)"),
    "h": re.compile(r"Height:\s+(\d+)"),
}


def linux_windows() -> list[tuple[str, str]]:
    require_linux_x11()
    if not shutil.which("xwininfo"):
        raise RuntimeError("xwininfo not found. Install x11-utils (Debian/Ubuntu: sudo apt install x11-utils).")
    run = _run(["xwininfo", "-root", "-tree"])
    if run.returncode != 0:
        err = (run.stderr or run.stdout).decode("utf-8", "replace").strip()
        raise RuntimeError(f"xwininfo failed: {err or 'no X11 display'}")
    found: list[tuple[str, str]] = []
    for line in run.stdout.decode("utf-8", "replace").splitlines():
        match = _XWININFO_NAME.search(line)
        if match and match.group(2):
            found.append((match.group(1), match.group(2)))
    return found


def linux_list_window_titles() -> list[str]:
    titles = []
    seen = set()
    for _, title in linux_windows():
        if title not in seen:
            titles.append(title)
            seen.add(title)
    return titles


def linux_find_window(title: str) -> tuple[str, str]:
    windows = linux_windows()
    for wid, name in windows:
        if name == title:
            return wid, name
    needle = title.lower()
    for wid, name in windows:
        if needle in name.lower():
            return wid, name
    if shutil.which("xdotool"):
        run = _run(["xdotool", "search", "--name", title])
        ids = [line.strip() for line in run.stdout.decode("utf-8", "replace").splitlines() if line.strip()]
        if ids:
            wid = hex(int(ids[0])) if ids[0].isdigit() else ids[0]
            return wid, title
    raise RuntimeError(f"no visible window matching {title!r} - is the emulator running on this DISPLAY?")


def linux_window_geometry(wid: str) -> tuple[int, int, int, int]:
    run = _run(["xwininfo", "-id", wid])
    if run.returncode != 0:
        raise RuntimeError(f"xwininfo could not read window {wid}")
    text = run.stdout.decode("utf-8", "replace")
    values = {}
    for key, pattern in _XWININFO_GEOM.items():
        match = pattern.search(text)
        if not match:
            raise RuntimeError(f"xwininfo output missing {key} for window {wid}")
        values[key] = int(match.group(1))
    if values["w"] < 50 or values["h"] < 50:
        raise RuntimeError(f"window {wid} is {values['w']}x{values['h']} - minimized?")
    return values["x"], values["y"], values["w"], values["h"]


def linux_window_region(title: str) -> tuple[int, int, int, int]:
    wid, _ = linux_find_window(title)
    return linux_window_geometry(wid)


def _linux_capture_import(wid: str) -> bytes | None:
    tool = shutil.which("import")
    if not tool:
        return None
    run = _run([tool, "-window", wid, "png:-"], timeout=12)
    if run.returncode == 0 and _looks_like_png(run.stdout):
        return run.stdout
    return None


def _linux_capture_mss(region: tuple[int, int, int, int]) -> bytes | None:
    try:
        import mss
        import mss.tools
    except ImportError:
        return None
    x, y, w, h = region
    try:
        with mss.mss() as sct:
            shot = sct.grab({"left": x, "top": y, "width": w, "height": h})
            return mss.tools.to_png(shot.rgb, shot.size)
    except Exception:
        return None


def _linux_capture_ffmpeg(region: tuple[int, int, int, int]) -> bytes | None:
    if not shutil.which("ffmpeg"):
        return None
    display = os.environ.get("DISPLAY", ":0")
    x, y, w, h = region
    run = _run(
        [
            "ffmpeg", "-nostdin", "-loglevel", "error",
            "-f", "x11grab", "-video_size", f"{w}x{h}",
            "-i", f"{display}+{x},{y}",
            "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-",
        ],
        timeout=12,
    )
    if run.returncode == 0 and _looks_like_png(run.stdout):
        return run.stdout
    return None


def _linux_capture_xwd(wid: str) -> bytes | None:
    if not shutil.which("xwd"):
        return None
    run = _run(["xwd", "-id", wid, "-silent"], timeout=12)
    if run.returncode != 0 or not run.stdout:
        return None
    convert = shutil.which("convert")
    if convert:
        converted = subprocess.run(
            [convert, "xwd:-", "png:-"], input=run.stdout, capture_output=True, timeout=12
        )
        if converted.returncode == 0 and _looks_like_png(converted.stdout):
            return converted.stdout
    try:
        return _png_from_image_bytes(run.stdout)
    except Exception:
        return None


def linux_window_png(title: str) -> bytes:
    wid, found = linux_find_window(title)
    region = linux_window_geometry(wid)
    for grabber in (
        lambda: _linux_capture_import(wid),
        lambda: _linux_capture_mss(region),
        lambda: _linux_capture_ffmpeg(region),
        lambda: _linux_capture_xwd(wid),
    ):
        png = grabber()
        if png:
            return png
    raise RuntimeError(
        f"could not capture window {found!r}. Install one of: ImageMagick (import), "
        "ffmpeg, xwd, or keep the mss Python package available."
    )


def linux_to_clipboard(text: str) -> None:
    payload = text.encode("utf-8")
    candidates = []
    if shutil.which("xclip"):
        candidates.append(["xclip", "-selection", "clipboard"])
    if shutil.which("xsel"):
        candidates.append(["xsel", "--clipboard", "--input"])
    if shutil.which("wl-copy"):
        candidates.append(["wl-copy"])
    for cmd in candidates:
        run = subprocess.run(cmd, input=payload, capture_output=True)
        if run.returncode == 0:
            return
    raise RuntimeError("could not copy to the clipboard. Install xclip or xsel.")


# --- macOS -------------------------------------------------------------------

def _macos_quartz_windows() -> list[dict] | None:
    try:
        from Quartz import (  # type: ignore
            CGWindowListCopyWindowInfo,
            kCGNullWindowID,
            kCGWindowListOptionOnScreenOnly,
        )
    except Exception:
        return None
    info = CGWindowListCopyWindowInfo(kCGWindowListOptionOnScreenOnly, kCGNullWindowID) or []
    windows = []
    for item in info:
        name = item.get("kCGWindowName") or ""
        owner = item.get("kCGWindowOwnerName") or ""
        title = name or owner
        if not title:
            continue
        bounds = item.get("kCGWindowBounds") or {}
        windows.append(
            {
                "id": int(item.get("kCGWindowNumber") or 0),
                "title": str(title),
                "owner": str(owner),
                "x": int(bounds.get("X", 0)),
                "y": int(bounds.get("Y", 0)),
                "w": int(bounds.get("Width", 0)),
                "h": int(bounds.get("Height", 0)),
            }
        )
    return windows


def _macos_applescript_windows() -> list[dict]:
    script = '''
    tell application "System Events"
      set out to ""
      repeat with proc in (every process whose visible is true)
        set pname to name of proc
        repeat with win in windows of proc
          try
            set wname to name of win
            set p to position of win
            set s to size of win
            set out to out & pname & tab & wname & tab & (item 1 of p) & tab & (item 2 of p) & tab & (item 1 of s) & tab & (item 2 of s) & linefeed
          end try
        end repeat
      end repeat
      return out
    end tell
    '''
    run = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=12)
    if run.returncode != 0:
        err = (run.stderr or run.stdout).strip()
        raise RuntimeError(
            "could not list macOS windows. Grant Accessibility permission to Terminal "
            f"(or the app that launched Python). {err}"
        )
    windows = []
    for line in run.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) != 6:
            continue
        owner, title, x, y, w, h = parts
        windows.append(
            {
                "id": 0,
                "title": title or owner,
                "owner": owner,
                "x": int(float(x)),
                "y": int(float(y)),
                "w": int(float(w)),
                "h": int(float(h)),
            }
        )
    return windows


def macos_windows() -> list[dict]:
    windows = _macos_quartz_windows()
    if windows is None:
        windows = _macos_applescript_windows()
    return windows


def macos_list_window_titles() -> list[str]:
    titles = []
    seen = set()
    for item in macos_windows():
        title = item["title"]
        if title and title not in seen:
            titles.append(title)
            seen.add(title)
    return titles


def macos_find_window(title: str) -> dict:
    windows = macos_windows()
    for item in windows:
        if item["title"] == title:
            return item
    needle = title.lower()
    for item in windows:
        hay = f"{item['title']} {item['owner']}".lower()
        if needle in hay:
            return item
    raise RuntimeError(f"no visible window matching {title!r} - is the emulator running?")


def macos_window_region(title: str) -> tuple[int, int, int, int]:
    item = macos_find_window(title)
    if item["w"] < 50 or item["h"] < 50:
        raise RuntimeError(f"window {item['title']!r} is {item['w']}x{item['h']} - minimized?")
    return item["x"], item["y"], item["w"], item["h"]


def macos_window_png(title: str) -> bytes:
    item = macos_find_window(title)
    fd, path = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    shot = Path(path)
    try:
        if item["id"]:
            cmd = ["screencapture", "-l", str(item["id"]), "-o", "-x", str(shot)]
        else:
            region = f"{item['x']},{item['y']},{item['w']},{item['h']}"
            cmd = ["screencapture", "-R", region, "-x", str(shot)]
        run = subprocess.run(cmd, capture_output=True, timeout=12)
        data = shot.read_bytes() if shot.exists() else b""
        if run.returncode != 0 or not _looks_like_png(data):
            err = (run.stderr or run.stdout).decode("utf-8", "replace").strip()
            raise RuntimeError(f"{MACOS_SCREEN_HINT} {err}".strip())
        return data
    finally:
        shot.unlink(missing_ok=True)


def macos_to_clipboard(text: str) -> None:
    run = subprocess.run(["pbcopy"], input=text.encode("utf-8"), capture_output=True)
    if run.returncode != 0:
        raise RuntimeError("could not copy to the clipboard with pbcopy")


# --- dispatch ----------------------------------------------------------------

def list_window_titles() -> list[str]:
    os_name = current_os()
    if os_name == "windows":
        return windows_list_window_titles()
    if os_name == "macos":
        return macos_list_window_titles()
    if os_name == "linux":
        return linux_list_window_titles()
    raise RuntimeError(f"window listing is not supported on {os_name}")


def list_windows() -> None:
    print("visible windows:")
    for title in list_window_titles():
        print(f"  {title}")


def window_region(title: str) -> tuple[int, int, int, int]:
    os_name = current_os()
    if os_name == "windows":
        return windows_window_region(title)
    if os_name == "macos":
        return macos_window_region(title)
    if os_name == "linux":
        return linux_window_region(title)
    raise RuntimeError(f"window capture is not supported on {os_name}")


def window_png(title: str) -> bytes:
    os_name = current_os()
    if os_name == "windows":
        return windows_window_png(title)
    if os_name == "macos":
        return macos_window_png(title)
    if os_name == "linux":
        return linux_window_png(title)
    raise RuntimeError(f"window capture is not supported on {os_name}")


def to_clipboard(text: str) -> None:
    os_name = current_os()
    if os_name == "windows":
        return windows_to_clipboard(text)
    if os_name == "macos":
        return macos_to_clipboard(text)
    if os_name == "linux":
        return linux_to_clipboard(text)
    raise RuntimeError(f"clipboard is not supported on {os_name}")


def hotkeys_available() -> tuple[bool, str]:
    try:
        from pynput import keyboard  # noqa: F401
    except Exception as exc:
        return False, (
            f"global hotkeys are unavailable ({exc}). Use --once, or on macOS grant "
            "Accessibility and Input Monitoring to Terminal."
        )
    if current_os() == "linux" and linux_session_kind() != "x11":
        return False, "global hotkeys need an X11 DISPLAY. " + (
            WAYLAND_HINT if linux_session_kind() == "wayland" else "Set DISPLAY or start Xvfb."
        )
    return True, ""
