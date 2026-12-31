import json
import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path

import claude_limits
import metrics


class Analytics(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.p = Path(tmp.name)

    def test_history(self):
        at = "2026-12-01T12:00:00Z"

        def counter(n):
            usage = dict(
                input_tokens=n,
                cached_input_tokens=n // 2,
                output_tokens=3,
                reasoning_output_tokens=2,
            )
            return dict(
                timestamp=at,
                type="event_msg",
                payload=dict(
                    type="token_count",
                    info=dict(total_token_usage=usage),
                    rate_limits=dict(
                        primary=dict(
                            used_percent=12, window_minutes=300, resets_at=1800000000
                        )
                    ),
                ),
            )

        rows = [
            dict(type="turn_context", payload=dict(model="a")),
            counter(10),
            counter(10),
            counter(20),
        ]
        f = self.p / "history.jsonl"
        f.write_text("\n".join(map(json.dumps, rows)))
        cache = {}

        def load():
            return metrics.history(cache, self.p, {"Codex": [self.p]})

        d, q, b = load()
        self.assertEqual(next(iter(d.values())), dict(input=10, cache=10, output=3))
        self.assertEqual(q["Codex", "5 hours"][1], 12)
        self.assertEqual(load()[0], d)
        with f.open("a") as out:
            out.write("\n" + json.dumps(counter(30)) + '\n{"type":"token_count"')
        self.assertEqual(next(iter(load()[0].values()))["input"], 15)
        f.unlink()
        self.assertFalse(load()[0])

    def test_claude(self):
        row = dict(
            type="assistant",
            timestamp="2026-01-01T12:00:00Z",
            message=dict(
                id="unique",
                model="example",
                usage=dict(
                    input_tokens=2,
                    cache_creation_input_tokens=5,
                    cache_read_input_tokens=10,
                    output_tokens=8,
                ),
            ),
        )
        (self.p / "a.jsonl").write_text((json.dumps(row) + "\n") * 2)
        d, _, _ = metrics.history({}, self.p, {"Claude": [self.p]})
        self.assertEqual(next(iter(d.values())), dict(input=7, cache=10, output=8))
        claude_limits.capture(
            json.dumps(
                {
                    "cwd": "sensitive",
                    "rate_limits": {
                        "five_hour": {
                            "used_percentage": 0,
                            "resets_at": 1800000000,
                            "private": "secret",
                        }
                    },
                }
            ),
            self.p,
        )
        snap = (self.p / "claude-limits.json").read_text()
        self.assertNotIn("secret", snap)
        self.assertNotIn("sensitive", snap)
        self.assertEqual(metrics.history({}, self.p, {})[1]["Claude", "5 hours"][1], 0)

    def test_trend(self):
        self.assertEqual(
            metrics.trend(
                [
                    ("completed", 1),
                    ("failed", 100),
                    ("completed", 3),
                    ("interrupted", 10),
                ]
            ),
            (4, 2, 1, 2),
        )
        self.assertEqual(metrics.period(2, date(2026, 1, 1))[0], date(2025, 12, 31))
        p = self.p / "test.sqlite"
        with sqlite3.connect(p) as c:
            c.executescript("""
            create table orchestration_v2_projection_runs(thread_id,provider,status,requested_at,completed_at,payload_json);
            create table orchestration_v2_projection_threads(thread_id,deleted_at);
            insert into orchestration_v2_projection_threads values(1,null);
            insert into orchestration_v2_projection_runs values(1,'test','completed','2026-01-01T12:00:00Z','2026-01-01T12:00:04Z','{}');
            insert into orchestration_v2_projection_runs values(1,'test','running','2026-01-01T12:00:00Z',null,'{}');
            """)
        c.close()
        self.assertEqual(list(metrics.performance(p).values()), [[("completed", 4)]])
