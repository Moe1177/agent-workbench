"""Read-only triage of T3 run and tool timings."""

import argparse
import json
import sqlite3
import time
from contextlib import closing
from datetime import datetime

import activity

LIVE = activity.ACTIVE | {"waiting"}
STOPPED = {"cancelled", "canceled", "failed", "interrupted", "rolled_back"}
P = "orchestration_v2_projection_"
WAITS = {
    "wait",
    "wait_agent",
    "sleep",
    "t3_thread_wait",
    "t3_background_wait",
    "wait_for_agent",
}


def timestamp(value):
    return (
        datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
        if value
        else None
    )


def merge(spans):
    out = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(b, out[-1][1]))
        else:
            out.append((a, b))
    return out


def measure(start, end, events, status, parent=None):
    work, wait = [], []
    pending = False
    for kind, tool, a, b in events:
        if a is None or a > end or (b is not None and b < start):
            continue
        if kind in ("user_input_request", "subagent") and b is None:
            pending = True
        if kind not in {
            "command_execution",
            "dynamic_tool",
            "file_change",
            "web_search",
            "assistant_message",
            "reasoning",
            "user_input_request",
            "subagent",
        }:
            continue
        bucket = (
            wait
            if kind == "dynamic_tool" and (tool or "").split("__")[-1] in WAITS
            else work
        )
        bucket.append((max(start, a), min(end, b if b is not None else end)))
    duration = max(0, end - start)

    def length(spans):
        return sum(b - a for a, b in merge(spans))

    waited = length(work + wait) - length(work)
    ratio = waited / duration if duration else 0
    cursor = start
    gap = 0
    for a, b in merge(work + wait):
        gap = max(gap, a - cursor)
        cursor = b
    quiet = end - cursor
    flags = []
    if status in LIVE and parent in STOPPED | {"deleted"}:
        flags.append("Parent " + parent)
    if (
        duration >= 600
        and status not in {"waiting", "queued", "preparing", "starting"}
        and not pending
    ):
        if ratio >= 0.95:
            flags.append("Mostly waiting")
        if quiet >= 600 and status == "running":
            flags.append("Quiet now")
        elif max(gap, quiet) >= duration * 0.95 and (work or wait):
            flags.append("Sparse activity")
    return dict(
        seconds=int(duration),
        wait_pct=round(100 * ratio, 1),
        quiet_seconds=int(quiet),
        flags=flags,
    )


def scan(path=activity.DB, now=None):
    now = time.time() if now is None else now
    with closing(
        sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)
    ) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        latest = {
            tid: (rid, ordinal, status, start, finish)
            for tid, rid, ordinal, status, start, finish in db.execute(f"""
            SELECT thread_id,run_id,ordinal,status,coalesce(json_extract(payload_json,'$.startedAt'),requested_at),completed_at
            FROM {P}runs ORDER BY ordinal""")
        }
        parents = {
            child: status
            for child, status in db.execute(f"""
            SELECT json_extract(i.payload_json,'$.childThreadId'),
              CASE WHEN t.deleted_at IS NOT NULL THEN 'deleted' ELSE r.status END
            FROM {P}turn_items i JOIN {P}threads t ON i.thread_id=t.thread_id
            LEFT JOIN {P}runs r ON r.thread_id=i.thread_id AND r.run_id=i.run_id
            WHERE i.type='subagent' ORDER BY i.updated_at""")
        }
        results = []
        for row in activity.snapshot(db):
            tid = row["id"]
            rid, ordinal, status, start, finish = latest.get(
                tid, (None, 1, row["status"], row["started"], row["updated"])
            )
            if status not in LIVE and status not in STOPPED | {"completed"}:
                continue
            start = timestamp(start)
            end = now if status in LIVE else timestamp(finish)
            if (
                start is None
                or end is None
                or end < start
                or (
                    status not in LIVE and (end - start < 600 or end < now - 30 * 86400)
                )
            ):
                continue
            parent = (
                parents.get(tid) if ordinal == 1 and row["kind"] == "subagent" else None
            )
            items = db.execute(
                f"""
                SELECT type,json_extract(payload_json,'$.toolName'),json_extract(payload_json,'$.startedAt'),
                    coalesce(json_extract(payload_json,'$.completedAt'),CASE WHEN status NOT IN ('running','waiting','pending','in_progress') THEN updated_at END)
                FROM {P}turn_items WHERE thread_id=? AND run_id IS ?""",
                (tid, rid),
            )
            events = (
                (kind, tool, timestamp(a), timestamp(b)) for kind, tool, a, b in items
            )
            stats = measure(start, end, events, status, parent)
            if status in LIVE or stats["flags"]:
                results.append(
                    dict(
                        id=tid,
                        title=row["title"],
                        project=row["project"],
                        status=status,
                        parent=parent,
                        **stats,
                    )
                )
        return sorted(
            results,
            key=lambda r: (r["status"] not in LIVE, not r["flags"], -r["seconds"]),
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Only flag live runs. Exit 1 if any need inspection.",
    )
    args = parser.parse_args()
    try:
        rows = scan()
    except (sqlite3.Error, ValueError, TypeError, OSError) as exc:
        parser.error("T3 timing data unavailable (" + type(exc).__name__ + ")")
    if args.check:
        rows = [r for r in rows if r["flags"] and r["status"] in LIVE]
    print(json.dumps(rows, indent=2))
    return int(args.check and bool(rows))


if __name__ == "__main__":
    raise SystemExit(main())
