from pathlib import Path

import headless
import launcher


def test_sdk_candidates_cover_each_os():
    env = {"HOME": "/home/me", "USERPROFILE": "C:/Users/me", "LOCALAPPDATA": "C:/Users/me/AppData/Local"}
    linux = [str(p) for p in launcher.sdk_candidates("linux", env)]
    mac = [str(p) for p in launcher.sdk_candidates("macos", env)]
    win = [str(p) for p in launcher.sdk_candidates("windows", env)]
    assert any(p.endswith("Android/Sdk") or p.endswith("Android\\Sdk") for p in linux)
    assert any("Library/Android/sdk" in p or "Library\\Android\\sdk" in p for p in mac)
    assert any("Android" in p and "Sdk" in p for p in win)


def test_find_sdk_prefers_explicit_root(tmp_path):
    sdk = tmp_path / "sdk"
    sdk.mkdir()
    assert launcher.find_sdk(sdk) == sdk


def test_tool_name_adds_exe_on_windows():
    assert launcher.tool_name("adb", "windows") == "adb.exe"
    assert launcher.tool_name("adb", "linux") == "adb"
    assert launcher.tool_name("emulator", "macos") == "emulator"


def test_list_avds_reads_ini_files(tmp_path):
    (tmp_path / "Medium_Phone_API_35.ini").write_text("path=x\n", encoding="utf-8")
    (tmp_path / "Pixel.ini").write_text("path=y\n", encoding="utf-8")
    assert launcher.list_avds(tmp_path) == ["Medium_Phone_API_35", "Pixel"]


def test_kvm_status_reports_missing_device(tmp_path):
    missing = tmp_path / "kvm"
    status = launcher.kvm_status(missing)
    assert status["ok"] is False
    assert "missing" in status["detail"]


def test_display_status_wayland_without_x11():
    status = launcher.display_status({"WAYLAND_DISPLAY": "wayland-0", "XDG_SESSION_TYPE": "wayland"})
    if launcher.current_os() == "linux":
        assert status["ok"] is False
        assert status["kind"] == "wayland"


def test_headless_helpers(tmp_path):
    ok, detail = headless.kvm_ready(tmp_path / "nope")
    assert ok is False
    cmd = headless.xvfb_command(":99", "1280x2400x24")
    assert cmd[0] == "Xvfb" and ":99" in cmd
    assert headless.dashboard_bind_warning("127.0.0.1", None) is None
    assert "HINGE_DASHBOARD_TOKEN" in headless.dashboard_bind_warning("0.0.0.0", None)
    assert headless.dashboard_bind_warning("0.0.0.0", "secret") is None


def test_host_status_has_expected_keys(monkeypatch):
    monkeypatch.setattr(launcher, "find_sdk", lambda sdk_root=None: Path("/sdk"))
    monkeypatch.setattr(launcher, "find_adb", lambda sdk=None, os_name=None: Path("/sdk/adb"))
    monkeypatch.setattr(launcher, "find_emulator", lambda sdk=None, os_name=None: Path("/sdk/emulator"))
    monkeypatch.setattr(launcher, "adb_devices", lambda adb=None: [])
    monkeypatch.setattr(launcher, "list_avds", lambda home=None: ["Medium_Phone_API_35"])
    status = launcher.host_status()
    assert set(status) >= {"os", "adb", "emulator", "kvm", "display", "window"}
    assert status["emulator"]["avds"] == ["Medium_Phone_API_35"]
