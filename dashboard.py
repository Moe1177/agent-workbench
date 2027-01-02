"""Local dashboard. Serves one page on loopback and stops when its window closes."""

import hmac
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import webbrowser
from collections import defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import activity
import agent_health
import memory_map
import metrics

HERE = Path(__file__).resolve().parent
PAGES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/server.js": ("adapters/server.js", "text/javascript; charset=utf-8"),
    "/icon.svg": ("icon.svg", "image/svg+xml"),
}
POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
    "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
STOP = "Stop work at the next safe point. Report what changed and any unfinished work."
TEMPORARY = re.compile("tmp[a-z0-9_]{8}")
LIMIT = 100_000
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def import_graph(folder):
    options = dict(cwd=folder, creationflags=HIDDEN, timeout=120)
    top = subprocess.check_output(["git", "rev-parse", "--show-toplevel"], **options)
    options["cwd"] = folder = Path(top.decode().strip())
    paths = subprocess.check_output(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        **options,
    )
    code = "import runpy,sys,json;paths=set(sys.stdin.buffer.read().decode().split(chr(0)))-{''};print(json.dumps({k:sorted(v) for k,v in runpy.run_path(sys.argv[1])['dependency_graph'](paths,paths)[1].items()}))"
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        exe = exe.with_name("python.exe")
    output = subprocess.check_output(
        [exe, "-I", "-c", code, HERE / "lab/architecture.py"], input=paths, **options
    )
    return folder, json.loads(output)


class Desk(ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = True

    def __init__(self, db=activity.DB, home=HERE):
        super().__init__(("127.0.0.1", 0), Page)
        self.db, self.home = db, home
        self.host = f"127.0.0.1:{self.server_port}"
        self.token = secrets.token_urlsafe(32)
        self.lock = threading.Lock()
        self.reading = threading.Lock()
        self.history = {}
        self.draft = {}
        self.windows = 0

    def handle_error(self, request, client_address):
        if not isinstance(sys.exception(), ConnectionError):
            super().handle_error(request, client_address)

    def watch(self, first=60, grace=3):
        deadline = time.monotonic() + first
        while time.monotonic() < deadline:
            if self.windows:
                deadline = time.monotonic() + grace
            time.sleep(0.2)
        self.shutdown()

    def live(self, query):
        return activity.threads(self.db)

    def health(self, query):
        return agent_health.scan(self.db)

    def checks(self, query):
        quality = activity.checks(self.home / "local/checks.jsonl")
        return dict(
            quality=[c for c in quality if not TEMPORARY.fullmatch(str(c["project"]))],
            mutations=list(activity.reports(self.home / "lab")),
        )

    def memory(self, query):
        try:
            projects, notice = activity.projects(self.db), ""
        except sqlite3.Error:
            projects = []
            notice = "T3 data is unavailable, so project names, project files and workbench decisions are missing here."
        return dict(memory_map.scan(projects, self.home), notice=notice)

    def graph(self, query):
        folder = Path(query.get("root", ""))
        if not folder.is_absolute() or not folder.is_dir():
            raise ValueError("Enter the full path of a folder on this computer.")
        try:
            root, edges = import_graph(folder)
        except subprocess.CalledProcessError:
            raise ValueError(
                "Could not map this folder. Choose a Git checkout that Git trusts."
            ) from None
        return dict(name=root.name, root=str(root), edges=edges)

    def projects(self, query):
        return [dict(name=n, path=str(p)) for n, p in activity.projects(self.db)]

    def usage(self, query):
        days = metrics.period(min(max(int(query.get("days", 30)), 1), 365))
        notices = []
        try:
            with self.reading:
                tokens, quotas, bad = metrics.history(self.history, self.home / "local")
            if bad:
                notices.append(f"{bad} malformed or unreadable usage records skipped.")
        except Exception as exc:
            tokens, quotas = {}, {}
            notices.append(f"Token usage is unavailable ({type(exc).__name__}).")
        try:
            runs = metrics.performance(self.db)
        except sqlite3.Error as exc:
            runs = {}
            notices.append(f"T3 runs are unavailable ({type(exc).__name__}).")
        windows = {(p, n): None for p in ("Codex", "Claude") for n in ("5 hours", "7 days")}
        groups = defaultdict(list)
        for (day, model), rows in runs.items():
            if day in days:
                for key in ((model, day), (model, ""), ("", day), ("", "")):
                    groups[key] += rows
        return dict(
            days=days,
            notices=notices,
            tokens=[
                dict(counts, day=day, model=model)
                for (day, _, model), counts in tokens.items()
                if day in days
            ],
            limits=[
                dict(provider=p, name=n, seen=s and dict(zip(("at", "used", "reset"), s)))
                for (p, n), s in (windows | quotas).items()
            ],
            runs=[
                dict(
                    zip(("runs", "completed", "failed", "median"), metrics.trend(rows)),
                    model=model,
                    day=day,
                )
                for (model, day), rows in groups.items()
            ],
        )

    def review(self, body):
        """Build the exact message for the user to confirm. Nothing is sent here."""
        rows = {r["id"]: r for r in activity.threads(self.db)}
        item = rows.get(body.get("id"))
        stop = body.get("stop") is True
        message = STOP if stop else str(body.get("message") or "").strip()
        if not item:
            raise ValueError("This thread is gone. Choose another one.")
        if not message:
            raise ValueError("Write an instruction first.")
        if stop and item["status"] not in activity.ACTIVE:
            raise ValueError("This thread is not running, so there is nothing to stop.")
        target = item
        if item["kind"] == "subagent":
            target = rows.get(item["parent"])
            if not target or not {target["status"], item["status"]} <= agent_health.LIVE:
                raise ValueError("A delegate can only be reached while it and its parent run.")
            message = f"For delegated task {item['id']} only, " + (
                "cancel it and report status."
                if stop
                else "relay this instruction if supported, otherwise report the limitation:\n"
                + message
            )
        ticket = secrets.token_urlsafe(16)
        self.draft = {ticket: (target, message)}
        return dict(
            ticket=ticket,
            title=target["title"],
            project=target["project"],
            message=message,
        )

    def send(self, body):
        confirmed = self.draft.pop(body.get("ticket"), None)
        if not confirmed:
            raise ValueError("This confirmation has expired. Review the message again.")
        try:
            activity.send(*confirmed, self.db)
        except subprocess.TimeoutExpired:
            raise RuntimeError(
                "T3 did not answer in time. Check the thread before sending again."
            ) from None
        return {}


READ = ("live", "health", "checks", "memory", "graph", "projects", "usage")
WRITE = ("review", "send")


class Page(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def start(self, status, kind):
        self.send_response(status)
        for name, value in {
            "Content-Type": kind,
            "Content-Security-Policy": POLICY,
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Cache-Control": "no-store",
        }.items():
            self.send_header(name, value)
        self.end_headers()

    def reply(self, status, data):
        self.start(status, "application/json")
        self.wfile.write(json.dumps(data, default=str).encode())

    def allowed(self, origins):
        own = f"http://{self.server.host}"
        return self.headers.get("Host") == self.server.host and self.headers.get(
            "Origin"
        ) in [own if o == "own" else o for o in origins]

    def trusted(self):
        given = self.headers.get("X-Workbench-Token") or ""
        return hmac.compare_digest(given.encode(), self.server.token.encode())

    def answer(self, names, argument):
        name = urlsplit(self.path).path.removeprefix("/api/")
        if name not in names:
            return self.reply(404, dict(error="Not found."))
        try:
            data = getattr(self.server, name)(argument())
        except sqlite3.Error as exc:
            self.reply(503, dict(error=f"T3 data is unavailable ({type(exc).__name__})."))
        except (ValueError, RuntimeError) as exc:
            self.reply(409, dict(error=str(exc)))
        except Exception as exc:
            self.reply(500, dict(error=f"Could not load this ({type(exc).__name__})."))
        else:
            self.reply(200, data)

    def do_GET(self):
        url = urlsplit(self.path)
        if not self.allowed([None, "own"]):
            return self.reply(403, dict(error="Refused."))
        if url.path in PAGES:
            name, kind = PAGES[url.path]
            self.start(200, kind)
            return self.wfile.write((HERE / "ui" / name).read_bytes())
        if not self.trusted():
            return self.reply(403, dict(error="Refused."))
        if url.path == "/api/alive":
            return self.alive()
        self.answer(READ, lambda: dict(parse_qsl(url.query)))

    def do_POST(self):
        size = self.headers.get("Content-Length") or ""
        size = int(size) if size.isdecimal() else 0
        raw = self.rfile.read(min(size, 10 * LIMIT))
        if not (self.allowed(["own"]) and self.trusted()):
            return self.reply(403, dict(error="Refused."))
        if size > LIMIT:
            return self.reply(413, dict(error="This message is too long."))

        def body():
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError("Unexpected request.")
            return data

        self.answer(WRITE, body)

    def alive(self):
        """A newline every 5 seconds tells the page to refresh. A failed write means it closed."""
        self.start(200, "application/octet-stream")
        with self.server.lock:
            self.server.windows += 1
        try:
            beat = 0
            while True:
                self.wfile.write(b"." if beat % 5 else b"\n")
                beat += 1
                time.sleep(1)
        except OSError:
            pass
        finally:
            with self.server.lock:
                self.server.windows -= 1


def open_window(url):
    names = ("msedge", "chrome", "google-chrome", "chromium")
    installed = [
        Path(os.environ[base]) / path
        for path in (
            "Microsoft/Edge/Application/msedge.exe",
            "Google/Chrome/Application/chrome.exe",
        )
        for base in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA")
        if base in os.environ
    ]
    for exe in [*map(shutil.which, names), *installed]:
        if exe and Path(exe).is_file():
            subprocess.Popen([exe, f"--app={url}", "--window-size=1280,860"])
            return
    webbrowser.open(url)


def main():
    desk = Desk()
    threading.Thread(target=desk.watch, daemon=True).start()
    open_window(f"http://{desk.host}/#{desk.token}")
    print("Dashboard open. It stops when you close its window.")
    try:
        desk.serve_forever()
    except KeyboardInterrupt:
        pass
    desk.server_close()


if __name__ == "__main__":
    main()
