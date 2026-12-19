import json
import os
import threading
import time
from http.client import HTTPConnection
from pathlib import Path

import pytest

import ui


def test_pending_reads_run_questions():
    assert ui.pending("stopped here, 2 photo(s) on screen. like one? [y/n/q] ") == {
        "kind": "decide", "question": "stopped here, 2 photo(s) on screen. like one?"}
    q = "comment: \"it's lovely - really\" - enter to keep, type a new one, or - for none: "
    assert ui.pending(q) == {"kind": "comment", "suggestion": "it's lovely - really"}
    assert ui.pending("approve: photo on-screen, comment 'hello there' [y/n/q] ") == {
        "kind": "approve", "photo": "on-screen", "comment": "hello there"}
    assert ui.pending("approve: photo first, comment None [y/n/q] ") == {
        "kind": "approve", "photo": "first", "comment": ""}


def test_prompts_error_rejects_untypeable_lines():
    assert ui.prompts_error("hi there\n\nnice photo\n") is None
    assert "not printable ASCII" in ui.prompts_error("hi\nnice ❤\n")


def test_tokens_match_is_constant_time_and_optional():
    assert ui.tokens_match("", "")
    assert ui.tokens_match("secret", "secret")
    assert not ui.tokens_match("nope", "secret")
    assert not ui.tokens_match("", "secret")


@pytest.fixture
def server(tmp_path, monkeypatch):
    comments = tmp_path / "prompts.txt"
    comments.write_text("hello there\n", encoding="utf-8")
    people = tmp_path / "people"
    people.mkdir()
    (people / "likes.log").write_text(
        "2026-09-28 23:15:02\t2026-09-28_231502\ton-screen\tyou look happy\n", encoding="utf-8"
    )
    folder = people / "2026-09-28_231502"
    folder.mkdir()
    (folder / "profile.md").write_text("# liked\n", encoding="utf-8")
    (folder / "01.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"x" * 40)

    monkeypatch.setattr(ui.hinge, "COMMENTS", comments)
    monkeypatch.setattr(ui.hinge, "PEOPLE", people)
    monkeypatch.setattr(ui.hinge, "LOG", people / "likes.log")
    monkeypatch.setattr(ui.hinge, "liked_today", lambda: 1)
    monkeypatch.setattr(ui.hinge, "screen", lambda: b"\x89PNG\r\n\x1a\nfake")
    monkeypatch.setattr(ui.launcher, "host_status", lambda sdk_root=None: {
        "os": "linux", "adb": {"ok": True}, "emulator": {"running": False, "avds": []},
        "kvm": {"ok": True}, "display": {"ok": True, "detail": "X11"}, "window": {"ok": False, "detail": "missing"},
    })
    monkeypatch.delenv("HINGE_DASHBOARD_TOKEN", raising=False)
    ui.sessions.clear()
    httpd = ui.serve("127.0.0.1", 0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()


def request(httpd, method, path, body=None, headers=None):
    conn = HTTPConnection("127.0.0.1", httpd.server_address[1], timeout=5)
    payload = None if body is None else json.dumps(body)
    hdrs = dict(headers or {})
    if payload is not None:
        hdrs.setdefault("Content-Type", "application/json")
    conn.request(method, path, body=payload, headers=hdrs)
    response = conn.getresponse()
    data = response.read()
    conn.close()
    return response.status, response.getheader("Content-Type"), data, response


def test_dashboard_serves_html_state_prompts_and_health(server):
    status, kind, data, _ = request(server, "GET", "/")
    assert status == 200
    assert "text/html" in kind
    assert b"hinge-automation dashboard" in data

    status, _, data, _ = request(server, "GET", "/state")
    assert status == 200
    state = json.loads(data)
    assert state["today"] == 1
    assert "running" in state

    status, _, data, _ = request(server, "GET", "/prompts")
    assert json.loads(data)["text"].startswith("hello")

    status, _, data, _ = request(server, "GET", "/api/health")
    health = json.loads(data)
    assert health["os"] == "linux"

    status, kind, data, _ = request(server, "GET", "/frame.png")
    assert status == 200
    assert kind == "image/png"


def test_history_endpoints_read_likes_log(server):
    status, _, data, _ = request(server, "GET", "/api/history")
    likes = json.loads(data)["likes"]
    assert likes[0]["folder"] == "2026-09-28_231502"

    status, _, data, _ = request(server, "GET", "/api/history/2026-09-28_231502")
    assert json.loads(data)["profile"].startswith("# liked")

    status, _, data, _ = request(server, "GET", "/api/history/../secrets")
    assert status == 404


def test_token_auth_protects_api_and_accepts_login(server, monkeypatch):
    monkeypatch.setenv("HINGE_DASHBOARD_TOKEN", "s3cret")
    status, _, data, _ = request(server, "GET", "/state")
    assert status == 401
    assert json.loads(data)["auth_required"] is True

    status, _, data, _ = request(server, "GET", "/")
    assert status == 200

    status, _, data, response = request(server, "POST", "/api/login", {"token": "s3cret"})
    assert status == 200
    cookie = response.getheader("Set-Cookie")
    assert "hinge_dashboard_token=" in cookie

    status, _, data, _ = request(server, "GET", "/state", headers={"Authorization": "Bearer s3cret"})
    assert status == 200

    status, _, data, _ = request(server, "POST", "/api/login", {"token": "wrong"})
    assert status == 401


def test_prompts_post_validates_ascii(server):
    status, _, data, _ = request(server, "POST", "/prompts", {"text": "nice photo\n"})
    assert status == 200
    status, _, data, _ = request(server, "POST", "/prompts", {"text": "nope ❤\n"})
    assert status == 400


def test_settings_endpoints_persist(server, monkeypatch, tmp_path):
    path = tmp_path / "settings.json"
    monkeypatch.setattr(ui.settings, "PATH", path)

    status, _, data, _ = request(server, "GET", "/api/settings")
    assert status == 200
    assert json.loads(data)["cap"] == 5
    assert json.loads(data)["source"] == "list"

    body = {"account": "Riles main", "market": "San Diego", "cap": 12, "auto": True,
            "source": "model", "full": True, "provider": "openai"}
    status, _, data, _ = request(server, "POST", "/api/settings", body)
    assert status == 200
    assert json.loads(data) == body
    assert json.loads(path.read_text()) == body

    status, _, data, _ = request(server, "GET", "/api/settings")
    assert json.loads(data)["account"] == "Riles main"

    status, _, data, _ = request(server, "POST", "/api/settings", {"cap": 0, "source": "video"})
    saved = json.loads(data)
    assert saved["cap"] == 1
    assert saved["source"] == "list"


def test_start_falls_back_to_saved_settings(server, monkeypatch, tmp_path):
    monkeypatch.setattr(ui.settings, "PATH", tmp_path / "settings.json")
    ui.settings.save({"cap": 7, "source": "none", "auto": True, "full": True, "provider": "openai"})
    calls = []
    monkeypatch.setattr(ui.hinge, "run",
                        lambda cap, source, full, auto, provider, **kw: calls.append((cap, source, full, auto, provider)))
    status, _, data, _ = request(server, "POST", "/start", {})
    assert status == 200
    deadline = time.time() + 5
    while not calls and time.time() < deadline:
        time.sleep(0.05)
    assert calls == [(7, "none", True, True, "openai")]
