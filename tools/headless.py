"""Helpers used by the headless Linux runner and its tests."""
from __future__ import annotations

import os
import shutil
from pathlib import Path


def kvm_ready(path: str | Path = "/dev/kvm") -> tuple[bool, str]:
    device = Path(path)
    if not device.exists():
        return False, f"{device} is missing. Enable virtualization and install qemu-kvm."
    if not os.access(device, os.R_OK | os.W_OK):
        return False, f"{device} is not accessible. Add this user to the kvm group."
    return True, str(device)


def xvfb_command(display: str = ":99", screen: str = "1280x2400x24") -> list[str]:
    return ["Xvfb", display, "-screen", "0", screen, "-ac", "+extension", "GLX", "+render", "-noreset"]


def require_headless_tools() -> list[str]:
    missing = [name for name in ("Xvfb", "xdpyinfo") if not shutil.which(name)]
    return missing


def dashboard_bind_warning(host: str, token: str | None) -> str | None:
    if host in ("127.0.0.1", "localhost", "::1"):
        return None
    if token:
        return None
    return f"dashboard host is {host} and HINGE_DASHBOARD_TOKEN is not set"
