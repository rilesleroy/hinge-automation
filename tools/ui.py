import argparse
import ast
import hmac
import json
import os
import queue
import re
import secrets
import sys
import threading
import time
import webbrowser
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import hinge
import launcher
import settings

PAGE = Path(__file__).with_name("ui.html")
COOKIE = "hinge_dashboard_token"
FOLDER = re.compile(r"^\d{4}-\d{2}-\d{2}_\d{6}$")
lock = threading.Lock()
answers = queue.Queue()
stop = threading.Event()
state = {"running": False, "pending": None, "log": [], "cap": 5}
sessions: set[str] = set()


def dashboard_token() -> str:
    return (os.environ.get("HINGE_DASHBOARD_TOKEN") or "").strip()


def say(msg):
    with lock:
        state["log"] = (state["log"] + [f"{time.strftime('%H:%M:%S')}  {msg}"])[-200:]


def pending(question):
    if question.startswith("comment: "):
        return {"kind": "comment", "suggestion": ast.literal_eval(question[9:question.rindex(" - enter")])}
    if question.startswith("approve: "):
        body = question[len("approve: "):question.rindex(" [y/n/q] ")]
        which, _, comment = body.partition(", comment ")
        try:
            comment = ast.literal_eval(comment)
        except (ValueError, SyntaxError):
            comment = None
        return {"kind": "approve", "photo": which.removeprefix("photo "), "comment": comment or ""}
    return {"kind": "decide", "question": question.removesuffix(" [y/n/q] ")}


def ask(question):
    with lock:
        state["pending"] = pending(question)
    answer = "q" if stop.is_set() else answers.get()
    with lock:
        state["pending"] = None
    say(f"answer: {answer or 'keep the comment'}")
    return answer


def start(opts):
    saved = settings.load()
    merged = {**saved, **{k: v for k, v in opts.items() if v is not None}}
    merged = settings.clean(merged)
    with lock:
        if state["running"]:
            return
        state.update(running=True, cap=int(merged["cap"]))
    stop.clear()
    while not answers.empty():
        answers.get_nowait()

    def work():
        try:
            hinge.run(int(merged["cap"]), merged["source"], bool(merged["full"]), bool(merged["auto"]), merged["provider"],
                      ask=ask, say=say, stopped=stop.is_set)
        except hinge.Stop as e:
            say(f"stopped: {e}")
        except Exception as e:
            say(f"error: {e!r}")
        finally:
            with lock:
                state.update(running=False, pending=None)
            say("run ended")

    threading.Thread(target=work, daemon=True).start()


def prompts_error(text):
    for line in text.splitlines():
        if line.strip() and not (line.strip().isascii() and line.strip().isprintable()):
            return f"not printable ASCII: {line.strip()!r}"
    return None


def tokens_match(given: str, expected: str) -> bool:
    if not expected:
        return True
    if not given:
        return False
    return hmac.compare_digest(given.encode("utf-8"), expected.encode("utf-8"))


def request_token(handler: BaseHTTPRequestHandler) -> str:
    header = handler.headers.get("Authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    custom = handler.headers.get("X-Hinge-Token", "").strip()
    if custom:
        return custom
    cookie = SimpleCookie()
    if handler.headers.get("Cookie"):
        cookie.load(handler.headers.get("Cookie"))
        if COOKIE in cookie:
            return cookie[COOKIE].value
    query = parse_qs(urlparse(handler.path).query)
    if query.get("token"):
        return query["token"][0]
    return ""


def authorized(handler: BaseHTTPRequestHandler) -> bool:
    expected = dashboard_token()
    if not expected:
        return True
    given = request_token(handler)
    if given in sessions:
        return True
    return tokens_match(given, expected)


def history_entries() -> list[dict]:
    rows = []
    if hinge.LOG.exists():
        for line in hinge.LOG.read_text(encoding="utf-8").splitlines():
            parts = line.split("\t")
            if len(parts) < 3:
                continue
            rows.append({
                "when": parts[0],
                "folder": parts[1],
                "photo": parts[2],
                "comment": parts[3] if len(parts) > 3 else "",
            })
    rows.reverse()
    return rows


def history_detail(name: str) -> dict | None:
    if not FOLDER.match(name):
        return None
    folder = hinge.PEOPLE / name
    if not folder.is_dir():
        return None
    profile = folder / "profile.md"
    frames = sorted(p.name for p in folder.glob("*.png"))
    return {
        "folder": name,
        "profile": profile.read_text(encoding="utf-8") if profile.exists() else "",
        "frames": frames,
    }


class Server(ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = True


class Handler(BaseHTTPRequestHandler):
    def reply(self, body, kind="application/json", code=200, headers=None):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def path_only(self):
        return urlparse(self.path).path

    def require_auth(self):
        if authorized(self):
            return True
        self.reply({"error": "unauthorized", "auth_required": True}, code=401)
        return False

    def read_json(self):
        length = int(self.headers.get("Content-Length", 0) or 0)
        raw = self.rfile.read(length) if length else b"{}"
        if not raw:
            return {}
        return json.loads(raw)

    def do_GET(self):
        path = self.path_only()
        if path == "/":
            self.reply(PAGE.read_bytes(), "text/html; charset=utf-8")
            return
        if path == "/favicon.ico":
            self.reply(b"", "image/x-icon", code=204)
            return
        if path == "/api/auth":
            self.reply({"required": bool(dashboard_token()), "ok": authorized(self)})
            return
        if not self.require_auth():
            return
        if path.startswith("/frame.png"):
            try:
                self.reply(hinge.screen(), "image/png")
            except Exception as e:
                self.reply({"error": str(e)}, code=503)
        elif path == "/state":
            with lock:
                payload = {**state, "today": hinge.liked_today()}
            self.reply(payload)
        elif path == "/prompts":
            self.reply({"text": hinge.COMMENTS.read_text(encoding="utf-8")})
        elif path == "/api/settings":
            self.reply(settings.load())
        elif path in ("/health", "/api/health", "/api/host"):
            self.reply(launcher.host_status())
        elif path == "/api/history":
            self.reply({"likes": history_entries()})
        elif path.startswith("/api/history/"):
            name = path.rsplit("/", 1)[-1]
            detail = history_detail(name)
            if not detail:
                return self.reply({"error": "not found"}, code=404)
            self.reply(detail)
        elif path.startswith("/api/history-frame/"):
            parts = path.strip("/").split("/")
            if len(parts) != 4:
                return self.reply({"error": "not found"}, code=404)
            _, _, folder, frame = parts
            if not FOLDER.match(folder) or not re.fullmatch(r"\d{2}\.png", frame):
                return self.reply({"error": "not found"}, code=404)
            target = hinge.PEOPLE / folder / frame
            if not target.is_file():
                return self.reply({"error": "not found"}, code=404)
            self.reply(target.read_bytes(), "image/png")
        else:
            self.reply({"error": "not found"}, code=404)

    def do_POST(self):
        path = self.path_only()
        if path == "/api/login":
            body = self.read_json()
            expected = dashboard_token()
            given = str(body.get("token", ""))
            if expected and not tokens_match(given, expected):
                return self.reply({"error": "invalid token"}, code=401)
            session = secrets.token_urlsafe(24)
            sessions.add(session)
            cookie = f"{COOKIE}={session}; Path=/; HttpOnly; SameSite=Lax"
            return self.reply({"ok": True, "required": bool(expected)}, headers={"Set-Cookie": cookie})
        if path == "/api/auth":
            return self.reply({"required": bool(dashboard_token()), "ok": authorized(self)})
        if not self.require_auth():
            return
        body = self.read_json()
        if path == "/start":
            start(body)
        elif path == "/answer":
            answers.put(str(body.get("answer", "")))
        elif path == "/stop":
            stop.set()
            answers.put("q")
        elif path == "/prompts":
            error = prompts_error(body.get("text", ""))
            if error:
                return self.reply({"error": error}, code=400)
            hinge.COMMENTS.write_text(body["text"].strip() + "\n", encoding="utf-8", newline="\n")
        elif path == "/api/settings":
            return self.reply(settings.save(body))
        elif path == "/api/emulator/start":
            try:
                avd = str(body.get("avd") or os.environ.get("HINGE_AVD") or launcher.DEFAULT_AVD)
                self.reply(launcher.start_emulator(avd, wait=bool(body.get("wait", False))))
            except Exception as e:
                return self.reply({"error": str(e)}, code=500)
            return
        elif path == "/api/emulator/stop":
            try:
                self.reply(launcher.stop_emulator())
            except Exception as e:
                return self.reply({"error": str(e)}, code=500)
            return
        elif path == "/api/emulator/restart":
            try:
                avd = str(body.get("avd") or os.environ.get("HINGE_AVD") or launcher.DEFAULT_AVD)
                self.reply(launcher.restart_emulator(avd))
            except Exception as e:
                return self.reply({"error": str(e)}, code=500)
            return
        else:
            return self.reply({"error": "not found"}, code=404)
        self.reply({"ok": True})

    def log_message(self, *args):
        pass


def serve(host="127.0.0.1", port=8765):
    return Server((host, port), Handler)


def main():
    p = argparse.ArgumentParser(description="Web management dashboard for hinge.py run")
    p.add_argument("--host", default=os.environ.get("HINGE_DASHBOARD_HOST", "127.0.0.1"))
    p.add_argument("--port", type=int, default=int(os.environ.get("HINGE_DASHBOARD_PORT", "8765")))
    p.add_argument("--no-browser", action="store_true")
    a = p.parse_args()
    server = serve(a.host, a.port)
    shown = "127.0.0.1" if a.host in ("0.0.0.0", "::") else a.host
    url = f"http://{shown}:{a.port}/"
    print(f"hinge dashboard on http://{a.host}:{a.port}/ - ctrl+c to quit", flush=True)
    if a.host not in ("127.0.0.1", "localhost", "::1") and not dashboard_token():
        print("WARNING: dashboard is reachable beyond localhost and HINGE_DASHBOARD_TOKEN is not set.", flush=True)
    open_browser = not a.no_browser and a.host in ("127.0.0.1", "localhost")
    if sys.platform.startswith("linux") and not os.environ.get("DISPLAY"):
        open_browser = False
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        stop.set()
        answers.put("q")


if __name__ == "__main__":
    main()
