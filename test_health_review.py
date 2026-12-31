import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import agent_health as health
import review_gate


class Health(unittest.TestCase):
    def test_wait_overlap(self):
        waits = [
            ("dynamic_tool", "mcp__t3-code__t3_background_wait", 0, 980),
            ("dynamic_tool", "sleep", 10, 990),
        ]
        result = health.measure(0, 1000, waits, "completed")
        self.assertEqual(result["wait_pct"], 99)
        self.assertEqual(result["flags"], ["Mostly waiting"])
        for kind in ["command_execution", "user_input_request", "subagent"]:
            busy = health.measure(0, 1000, waits + [(kind, None, 0, None)], "running")
            self.assertEqual(busy["wait_pct"], 0)
            self.assertFalse(busy["flags"])

    def test_quiet_and_sparse(self):
        self.assertEqual(health.measure(0, 1000, [], "running")["flags"], ["Quiet now"])
        self.assertFalse(health.measure(0, 1000, [], "waiting")["flags"])
        self.assertEqual(
            health.measure(0, 1000, [("file_change", None, 990, 1000)], "completed")[
                "flags"
            ],
            ["Sparse activity"],
        )
        self.assertFalse(health.measure(0, 100, [], "running", "completed")["flags"])

    def test_launching_run_and_native_node(self):
        p = health.P
        t = "2026-01-01T01:00:00Z"
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "t3"
            with closing(sqlite3.connect(db)) as c:
                c.executescript(f"""
                create table projection_projects(project_id,title);
                create table {p}threads(thread_id,project_id,title,default_provider,created_at,updated_at,payload_json,archived_at,deleted_at);
                create table {p}runs(thread_id,run_id,ordinal,status,requested_at,completed_at,provider_instance_id,payload_json);
                create table {p}nodes(thread_id,run_id,kind,status,started_at,completed_at);
                create table {p}turn_items(thread_id,run_id,type,status,updated_at,payload_json);
                insert into {p}threads values('p',1,'parent','x','{t}','{t}','{{}}',null,null),
                ('c',1,'child','x','{t}','{t}',json_object('lineage',json_object('parentThreadId','p','relationshipToParent','subagent')),null,null);
                insert into {p}runs values('p','one',1,'cancelled','{t}','{t}','x','{{}}'),('p','two',2,'running','{t}',null,'x','{{}}');
                insert into {p}nodes values('c',null,'root_turn','running','{t}',null);
                insert into {p}turn_items values('p','one','subagent','cancelled','{t}',json_object('childThreadId','c'));
                """)
                rows = health.scan(db, health.timestamp(t) + 30)
                self.assertEqual(rows[0]["flags"], ["Parent cancelled"])
                c.execute(
                    f"update {p}nodes set status='completed',completed_at=?", (t,)
                )
                c.commit()
                self.assertEqual(health.activity.threads(db)[-1]["status"], "completed")
                self.assertEqual(len(health.scan(db, health.timestamp(t) + 30)), 1)


class Review(unittest.TestCase):
    def test_alias(self):
        with self.assertRaises(ValueError):
            review_gate.validate(
                dict(
                    base="a",
                    head="b",
                    author="claudeAgent",
                    reviewer="Anthropic",
                    evidence="review",
                ),
                "a",
                "b",
            )

    def test_real_hook(self):
        with tempfile.TemporaryDirectory() as tmp:

            def run(*args, ok=True):
                result = subprocess.run(args, cwd=tmp, text=True, capture_output=True)
                self.assertEqual(result.returncode == 0, ok, result.stderr)
                return result.stdout.strip()

            gate = (sys.executable, str(Path(review_gate.__file__).resolve()))
            run("git", "init", "--template=", "-b", "main")
            run("git", "init", "--template=", "--bare", "remote.git")
            run("git", "config", "user.name", "Test")
            run("git", "config", "user.email", "test@example.invalid")
            run("git", "config", "commit.gpgsign", "false")
            run(*gate, "install-hook")
            run(*gate, "install-hook", ok=False)
            base = "NEW"
            for title, ref in (
                ("initial", "main"),
                ("update", "main"),
                ("release", "v1"),
            ):
                if ref == "main":
                    run("git", "commit", "--allow-empty", "-m", title)
                else:
                    base = "NEW"
                    run("git", "tag", "-a", ref, "-m", title)
                head = run("git", "rev-parse", ref)
                push = ("git", "push", "remote.git", ref)
                run(*push, ok=False)
                run(
                    *gate,
                    "record",
                    "--base",
                    base,
                    "--head",
                    head,
                    "--author",
                    "openai",
                    "--reviewer",
                    "anthropic",
                    "--evidence",
                    "fixture",
                    "--approved",
                )
                run(*push)
                base = head
