import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import activity


class Activity(unittest.TestCase):
    def test_projection_and_send(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "data.sqlite"
            db = sqlite3.connect(p)
            db.executescript("""
              create table projection_projects(project_id,title);
              create table orchestration_v2_projection_threads(thread_id,project_id,title,default_provider,created_at,updated_at,payload_json,archived_at,deleted_at);
              create table orchestration_v2_projection_runs(thread_id,status,requested_at,completed_at,provider_instance_id,payload_json,ordinal);
              insert into projection_projects values('a','Test');
              insert into orchestration_v2_projection_threads values('t','a','Build','local',0,0,'{}',null,null);
              insert into orchestration_v2_projection_runs values('t','completed',1,2,'test','{}',1),('t','running',3,null,'test','{}',2);
            """)
            db.close()
            (row,) = activity.threads(p)
            self.assertEqual(row["status"], "running")
            with (
                patch("activity.cli", return_value="t3"),
                patch("activity.subprocess.run") as send,
            ):
                send.return_value.returncode = 0
                activity.send(row, "review & report", p)
                self.assertEqual(
                    send.call_args.args[0], ["t3", "thread", "send", "t", "-"]
                )
                self.assertEqual(send.call_args.kwargs["input"], b"review & report")
                with self.assertRaises(RuntimeError):
                    activity.send(dict(row, started=1), "x", p)
                self.assertEqual(send.call_count, 1)

    def test_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            data = dict(
                baseline=dict(state="green"),
                restore=dict(state="green"),
                mutants=[dict(state="killed"), dict(state="timeout")],
            )
            (folder / "run.jsonl").write_text(json.dumps(data))
            self.assertEqual(
                list(activity.reports(folder)),
                [("run.jsonl", 1, 1, 0, 1, "Incomplete")],
            )
