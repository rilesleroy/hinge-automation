import os

import pytest

import desktop


def test_current_os_maps_known_platforms():
    assert desktop.current_os("win32") == "windows"
    assert desktop.current_os("darwin") == "macos"
    assert desktop.current_os("linux") == "linux"
    assert desktop.current_os("linux2") == "linux"


def test_linux_session_kind_prefers_x11_display():
    assert desktop.linux_session_kind({"DISPLAY": ":1", "WAYLAND_DISPLAY": "wayland-0"}) == "x11"
    assert desktop.linux_session_kind({"WAYLAND_DISPLAY": "wayland-0"}) == "wayland"
    assert desktop.linux_session_kind({"XDG_SESSION_TYPE": "wayland"}) == "wayland"
    assert desktop.linux_session_kind({}) == "none"


def test_require_linux_x11_explains_wayland():
    with pytest.raises(RuntimeError, match="Wayland"):
        desktop.require_linux_x11({"WAYLAND_DISPLAY": "wayland-0", "XDG_SESSION_TYPE": "wayland"})
    with pytest.raises(RuntimeError, match="DISPLAY is not set"):
        desktop.require_linux_x11({})
    desktop.require_linux_x11({"DISPLAY": ":99"})


def test_window_png_dispatches_to_mocked_backends(monkeypatch):
    monkeypatch.setattr(desktop, "windows_window_png", lambda title: b"win:" + title.encode())
    monkeypatch.setattr(desktop, "linux_window_png", lambda title: b"linux:" + title.encode())
    monkeypatch.setattr(desktop, "macos_window_png", lambda title: b"mac:" + title.encode())

    monkeypatch.setattr(desktop, "current_os", lambda platform=None: "windows")
    assert desktop.window_png("emu") == b"win:emu"
    monkeypatch.setattr(desktop, "current_os", lambda platform=None: "linux")
    assert desktop.window_png("emu") == b"linux:emu"
    monkeypatch.setattr(desktop, "current_os", lambda platform=None: "macos")
    assert desktop.window_png("emu") == b"mac:emu"


def test_window_region_and_clipboard_dispatch(monkeypatch):
    monkeypatch.setattr(desktop, "windows_window_region", lambda title: (1, 2, 3, 4))
    monkeypatch.setattr(desktop, "linux_window_region", lambda title: (5, 6, 7, 8))
    monkeypatch.setattr(desktop, "macos_window_region", lambda title: (9, 10, 11, 12))
    copied = []
    monkeypatch.setattr(desktop, "windows_to_clipboard", lambda text: copied.append(("w", text)))
    monkeypatch.setattr(desktop, "linux_to_clipboard", lambda text: copied.append(("l", text)))
    monkeypatch.setattr(desktop, "macos_to_clipboard", lambda text: copied.append(("m", text)))

    monkeypatch.setattr(desktop, "current_os", lambda platform=None: "windows")
    assert desktop.window_region("x") == (1, 2, 3, 4)
    desktop.to_clipboard("hi")
    monkeypatch.setattr(desktop, "current_os", lambda platform=None: "linux")
    assert desktop.window_region("x") == (5, 6, 7, 8)
    desktop.to_clipboard("hi")
    monkeypatch.setattr(desktop, "current_os", lambda platform=None: "macos")
    assert desktop.window_region("x") == (9, 10, 11, 12)
    desktop.to_clipboard("hi")
    assert copied == [("w", "hi"), ("l", "hi"), ("m", "hi")]


def test_linux_find_window_matches_exact_then_substring(monkeypatch):
    monkeypatch.setattr(
        desktop,
        "linux_windows",
        lambda: [("0x1", "Other"), ("0x2", "Android Emulator - Medium_Phone_API_35:5554")],
    )
    monkeypatch.setattr(desktop.shutil, "which", lambda _: None)
    assert desktop.linux_find_window("Android Emulator - Medium_Phone_API_35:5554")[0] == "0x2"
    assert desktop.linux_find_window("Medium_Phone")[0] == "0x2"
    with pytest.raises(RuntimeError, match="no visible window"):
        desktop.linux_find_window("missing")


def test_linux_window_geometry_parses_xwininfo(monkeypatch):
    class Result:
        returncode = 0
        stdout = b"""
        Absolute upper-left X:  40
        Absolute upper-left Y:  80
        Width: 415
        Height: 923
        """

    monkeypatch.setattr(desktop, "_run", lambda cmd, timeout=8: Result())
    assert desktop.linux_window_geometry("0x2") == (40, 80, 415, 923)


def test_linux_window_png_uses_first_working_grabber(monkeypatch):
    monkeypatch.setattr(desktop, "linux_find_window", lambda title: ("0x2", title))
    monkeypatch.setattr(desktop, "linux_window_geometry", lambda wid: (0, 0, 415, 923))
    monkeypatch.setattr(desktop, "_linux_capture_import", lambda wid: None)
    monkeypatch.setattr(desktop, "_linux_capture_mss", lambda region: b"\x89PNG\r\n\x1a\n" + b"x" * 40)
    png = desktop.linux_window_png("emu")
    assert png.startswith(b"\x89PNG")


def test_macos_find_window_matches_owner_or_title(monkeypatch):
    monkeypatch.setattr(
        desktop,
        "macos_windows",
        lambda: [{"id": 17, "title": "Android Emulator", "owner": "qemu", "x": 1, "y": 2, "w": 400, "h": 800}],
    )
    found = desktop.macos_find_window("qemu")
    assert found["id"] == 17
    with pytest.raises(RuntimeError, match="Screen Recording|no visible window"):
        desktop.macos_find_window("missing")


def test_macos_window_png_requires_screen_recording(monkeypatch, tmp_path):
    monkeypatch.setattr(
        desktop,
        "macos_find_window",
        lambda title: {"id": 9, "title": title, "owner": "emu", "x": 0, "y": 0, "w": 400, "h": 800},
    )

    def fake_run(cmd, capture_output=True, timeout=12):
        class Result:
            returncode = 1
            stderr = b"could not create image from window"
            stdout = b""
        return Result()

    monkeypatch.setattr(desktop.subprocess, "run", fake_run)
    with pytest.raises(RuntimeError, match="Screen Recording"):
        desktop.macos_window_png("emu")


def test_hotkeys_available_on_this_host():
    ok, reason = desktop.hotkeys_available()
    assert isinstance(ok, bool)
    assert isinstance(reason, str)


def test_importing_hinge_capture_does_not_need_win32():
    import hinge_capture as hc

    assert callable(hc.window_png)
    assert callable(hc.window_region)
    assert callable(hc.list_windows)
    assert callable(hc.to_clipboard)
