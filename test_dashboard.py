import http.client
import json
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import dashboard


def thread(key, status="running", **extra):
    row = dict(id=key, title=f"Title {key}", project="Demo", model="m", status=status)
    return dict(row, started="1", updated="1", parent=None, kind=None) | extra


class Dashboard(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.desk = dashboard.Desk(Path(tmp.name) / "missing.sqlite", Path(tmp.name))
        self.addCleanup(self.desk.server_close)
        self.server = threading.Thread(target=self.desk.serve_forever)
        self.server.start()
        self.addCleanup(self.server.join)
        self.addCleanup(self.desk.shutdown)

    def connect(self):
        link = http.client.HTTPConnection("127.0.0.1", self.desk.server_port, timeout=9)
        self.addCleanup(link.close)
        return link

    def call(self, path, body=None, **changed):
        headers = {
            "Host": self.desk.host,
            "Origin": f"http://{self.desk.host}",
            "X-Workbench-Token": self.desk.token,
        } | {k.replace("_", "-"): v for k, v in changed.items()}
        link = self.connect()
        link.request(
            "GET" if body is None else "POST",
            path,
            None if body is None else json.dumps(body),
            {k: v for k, v in headers.items() if v is not None},
        )
        reply = link.getresponse()
        return reply.status, reply.read(), reply.headers

    def test_access(self):
        self.assertEqual(self.desk.server_address[0], "127.0.0.1")
        self.assertEqual(self.call("/api/checks")[0], 200)
        self.assertEqual(self.call("/api/checks", Origin=None)[0], 200)
        port = self.desk.server_port
        refused = [
            dict(X_Workbench_Token=None),
            dict(X_Workbench_Token="wrong"),
            dict(X_Workbench_Token="\xe9"),
            dict(Host=f"evil.example:{port}"),
            dict(Host=f"localhost:{port}"),
            dict(Origin="http://evil.example"),
            dict(Origin="null"),
        ]
        with patch("dashboard.activity.send") as send:
            for changed in refused:
                for path in ("/api/live", "/api/alive"):
                    self.assertEqual(self.call(path, **changed)[0], 403, changed)
                self.assertEqual(self.call("/api/send", {}, **changed)[0], 403)
            self.assertEqual(self.call("/api/send", {}, Origin=None)[0], 403)
        send.assert_not_called()
        self.assertEqual(self.call("/", Host="evil.example")[0], 403)
        self.assertEqual(self.call("/api/send")[0], 404)
        self.assertEqual(self.call("/api/shutdown")[0], 404)
        self.assertEqual(self.call("/../dashboard.py")[0], 404)
        self.assertEqual(self.call("/api/send", ["x"])[0], 409)
        self.assertEqual(self.call("/api/review", dict(message="x" * 100_001))[0], 413)

    def test_page(self):
        for path in dashboard.PAGES:
            status, body, headers = self.call(path, X_Workbench_Token=None)
            self.assertEqual(status, 200)
            self.assertNotIn(self.desk.token.encode(), body)
            self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
        script = b"".join(self.call(p)[1] for p in ("/app.js", "/server.js")).decode()
        for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
            self.assertNotIn(sink, script)

    def test_unavailable_data(self):
        status, body, _ = self.call("/api/live")
        self.assertEqual(status, 503)
        self.assertIn("T3 data is unavailable", json.loads(body)["error"])
        self.assertEqual(self.call("/api/graph?root=relative")[0], 409)

    def test_send_needs_review(self):
        rows = [
            thread("p"),
            thread("c", parent="p", kind="subagent"),
            thread("old", "completed"),
            thread("late", "completed", parent="p", kind="subagent"),
        ]
        with (
            patch("dashboard.activity.threads", return_value=rows),
            patch("dashboard.activity.send") as send,
        ):

            def review(**body):
                status, reply, _ = self.call("/api/review", body)
                return status, json.loads(reply)

            self.assertEqual(review(id="p", message=" ")[0], 409)
            self.assertEqual(review(id="gone", message="x")[0], 409)
            self.assertEqual(review(id="old", stop=True)[0], 409)
            self.assertEqual(review(id="late", message="x")[0], 409)
            self.assertEqual(self.call("/api/send", dict(ticket="guess"))[0], 409)
            send.assert_not_called()

            _, first = review(id="p", message="first")
            status, draft = review(id="c", message="second")
            self.assertEqual((status, draft["title"]), (200, "Title p"))
            self.assertIn("For delegated task c only", draft["message"])
            self.assertEqual(
                self.call("/api/send", dict(ticket=first["ticket"]))[0], 409
            )
            send.assert_not_called()
            self.assertEqual(
                self.call("/api/send", dict(ticket=draft["ticket"]))[0], 200
            )
            send.assert_called_once_with(rows[0], draft["message"], self.desk.db)
            self.assertEqual(
                self.call("/api/send", dict(ticket=draft["ticket"]))[0], 409
            )
            self.assertEqual(send.call_count, 1)

    def test_usage(self):
        db = self.desk.db
        with sqlite3.connect(db) as c:
            c.executescript("""
            create table orchestration_v2_projection_runs(thread_id,provider,status,requested_at,completed_at,payload_json);
            create table orchestration_v2_projection_threads(thread_id,deleted_at);
            insert into orchestration_v2_projection_threads values(1,null);
            """)
            for model, status, seconds in (("a", "completed", 4), ("b", "failed", 9)):
                c.execute(
                    "insert into orchestration_v2_projection_runs values(1,?,?,"
                    "strftime('%Y-%m-%dT%H:%M:%SZ','now'),"
                    "strftime('%Y-%m-%dT%H:%M:%SZ','now',?),'{}')",
                    (model, status, f"+{seconds} seconds"),
                )
        c.close()
        with patch("dashboard.metrics.history", return_value=({}, {}, 2)):
            data = json.loads(self.call("/api/usage?days=7")[1])
        whole = {r["model"]: r for r in data["runs"] if not r["day"]}
        self.assertEqual(len(data["days"]), 7)
        self.assertEqual((whole[""]["runs"], whole[""]["failed"]), (2, 1))
        self.assertEqual(whole["a"]["median"], 4)
        self.assertEqual([w["seen"] for w in data["limits"]], [None] * 4)
        self.assertIn("2 malformed", data["notices"][0])

    def test_slow_usage_does_not_hide_an_open_window(self):
        reading, finish = threading.Event(), threading.Event()
        self.addCleanup(finish.set)

        def slow(*args):
            reading.set()
            finish.wait(9)
            return {}, {}, 0

        with patch("dashboard.metrics.history", side_effect=slow):
            usage = threading.Thread(target=self.call, args=("/api/usage",))
            usage.start()
            reading.wait(5)
            link = self.connect()
            link.request(
                "GET",
                "/api/alive",
                headers={"Host": self.desk.host, "X-Workbench-Token": self.desk.token},
            )
            link.getresponse()
            time.sleep(0.3)
            opened = self.desk.windows
            finish.set()
            usage.join()
        self.assertEqual(opened, 1)

    def test_stops_with_its_window(self):
        link = self.connect()
        link.request(
            "GET",
            "/api/alive",
            headers={"Host": self.desk.host, "X-Workbench-Token": self.desk.token},
        )
        reply = link.getresponse()
        self.assertEqual(reply.read(1), b"\n")
        watch = threading.Thread(target=self.desk.watch, args=(0.5, 0.5))
        watch.start()
        watch.join(1.5)
        self.assertTrue(watch.is_alive())
        reply.close()
        link.close()
        watch.join(8)
        self.assertFalse(watch.is_alive())
        self.server.join(2)
        self.assertFalse(self.server.is_alive())
