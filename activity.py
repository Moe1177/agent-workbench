"""Read T3 metadata locally. Commands go through T3's supported CLI."""

import json
import os
import shutil
import sqlite3
import subprocess
from collections import Counter
from contextlib import closing
from pathlib import Path

ACTIVE = {"running", "starting", "preparing", "queued"}
DB = Path(os.getenv("T3CODE_HOME", Path.home() / ".t3")) / "userdata/statev2.sqlite"
SQL = """
WITH ranked AS (
 SELECT thread_id,status,requested_at,completed_at,provider_instance_id,
        json_extract(payload_json,'$.modelSelection.model') AS model,
        row_number() OVER(PARTITION BY thread_id ORDER BY ordinal DESC) AS position
 FROM orchestration_v2_projection_runs
)
SELECT t.thread_id AS id, t.title AS title, coalesce(p.title,'Scratch') AS project,
       coalesce(r.model,json_extract(t.payload_json,'$.modelSelection.model'),t.default_provider) AS model,
       coalesce(r.status,'idle') AS status, coalesce(r.requested_at,t.created_at) AS started,
       coalesce(r.completed_at,t.updated_at) AS updated,
       json_extract(t.payload_json,'$.lineage.parentThreadId') AS parent,
       json_extract(t.payload_json,'$.lineage.relationshipToParent') AS kind
FROM orchestration_v2_projection_threads t
LEFT JOIN projection_projects p ON t.project_id=p.project_id
LEFT JOIN ranked r ON r.thread_id=t.thread_id AND r.position=1
WHERE t.deleted_at IS NULL AND t.archived_at IS NULL
ORDER BY updated DESC
"""


def threads(path=DB):
    with closing(
        sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)
    ) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        return snapshot(db)


def projects(path=DB):
    with closing(
        sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)
    ) as db:
        rows = db.execute(
            "SELECT title,workspace_root FROM projection_projects WHERE deleted_at IS NULL"
        )
        return [(title, Path(root)) for title, root in rows]


def snapshot(db):
    rows = [dict(row) for row in db.execute(SQL)]
    if db.execute(
        "SELECT 1 FROM sqlite_master WHERE name='orchestration_v2_projection_nodes'"
    ).fetchone():
        native = {
            r["thread_id"]: r
            for r in db.execute("""
            SELECT thread_id,status,started_at,completed_at
            FROM orchestration_v2_projection_nodes
            WHERE kind='root_turn' AND run_id IS NULL ORDER BY started_at
        """)
        }
        for row in rows:
            node = native.get(row["id"])
            if node and row["kind"] == "subagent" and row["status"] == "idle":
                row.update(
                    status=node["status"],
                    started=node["started_at"] or row["started"],
                    updated=node["completed_at"] or row["updated"],
                )
    return sorted(
        rows,
        key=lambda r: (
            0 if r["status"] in ACTIVE else 1 if r["status"] == "waiting" else 2
        ),
    )


def cli():
    exe = shutil.which("t3")
    if not exe:
        raise RuntimeError("T3 CLI not installed")
    if Path(exe).suffix.lower() in (".cmd", ".bat"):
        import re

        launcher = Path(exe).read_text(encoding="utf-8-sig")
        match = re.search(r'"([^"]+\\t3\.exe)"', launcher, re.I)
        if not match or not Path(match[1]).is_file():
            raise RuntimeError("Point PATH to the native T3 executable")
        return match[1]
    return exe


def send(item, message, db=DB):
    current = {r["id"]: r for r in threads(db)}.get(item["id"])
    if not current or any(
        current[k] != item[k] for k in ("status", "started", "title")
    ):
        raise RuntimeError("Thread changed. Refresh and review before sending.")
    if not message.strip() or item["id"].startswith("-"):
        raise ValueError("Invalid message or thread")
    result = subprocess.run(
        [cli(), "thread", "send", item["id"], "-"],
        input=message.encode(),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        timeout=25,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode:
        raise RuntimeError("T3 rejected the request. Check the thread in T3.")


def reports(folder):
    for p in sorted(
        folder.glob("*.jsonl"), key=lambda f: f.stat().st_mtime, reverse=True
    ):
        try:
            rows = [
                json.loads(s)
                for s in p.read_text(encoding="utf-8-sig").splitlines()
                if s.strip()
            ]
            if not rows or not all("mutants" in r and "baseline" in r for r in rows):
                continue
            counts = Counter(m["state"] for r in rows for m in r["mutants"])
            complete = all(
                r["baseline"]["state"] == "green"
                and r.get("restore", {}).get("state") == "green"
                and r["mutants"]
                for r in rows
            )
            yield (
                p.name,
                len(rows),
                counts["killed"],
                counts["survived"],
                counts["timeout"] + counts["error"],
                "Checked"
                if complete and not (counts["timeout"] + counts["error"])
                else "Incomplete",
            )
        except (OSError, ValueError, KeyError, TypeError):
            continue


def checks(path):
    from collections import deque

    if not path.is_file():
        return
    with path.open(encoding="utf8") as f:
        for line in reversed(deque(f, maxlen=100)):
            try:
                row = json.loads(line)
                if all(
                    k in row
                    for k in ("project", "at", "files", "architecture", "lint", "ok")
                ):
                    yield row
            except (ValueError, TypeError):
                continue
