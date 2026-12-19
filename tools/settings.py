"""Persisted account settings shared by the dashboard and the run loop.

Stored in ``settings.json`` at the repository root (gitignored). The file is
the single source of truth for the account label, market and the defaults a
dashboard run starts with; a run request may override them for that run only.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATH = ROOT / "settings.json"

DEFAULTS = {
    "account": "",
    "market": "",
    "cap": 5,
    "auto": False,
    "source": "list",
    "full": False,
    "provider": "auto",
}

SOURCES = ("none", "list", "model")
PROVIDERS = ("auto", "claude-cli", "anthropic", "openai")


def clean(raw) -> dict:
    """Return a complete settings dict with every field validated.

    Unknown or invalid values fall back to the default for that field, so a
    hand-edited or older ``settings.json`` never breaks a run.
    """
    data = dict(DEFAULTS)
    if not isinstance(raw, dict):
        return data
    for key in ("account", "market"):
        value = raw.get(key)
        if isinstance(value, str):
            data[key] = value.strip()[:80]
    cap = raw.get("cap")
    if isinstance(cap, (int, float)) and not isinstance(cap, bool):
        data["cap"] = max(1, min(100, int(cap)))
    for key in ("auto", "full"):
        if isinstance(raw.get(key), bool):
            data[key] = raw[key]
    if raw.get("source") in SOURCES:
        data["source"] = raw["source"]
    if raw.get("provider") in PROVIDERS:
        data["provider"] = raw["provider"]
    return data


def load() -> dict:
    try:
        return clean(json.loads(PATH.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return dict(DEFAULTS)


def save(raw: dict) -> dict:
    data = clean(raw)
    PATH.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return data
