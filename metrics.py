"""Local usage counters. Never persist session messages, paths or account identifiers."""

import json
import os
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import median


def instant(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone()


def windows(limits, provider, stamp):
    fields = (
        {"primary": "5 hours", "secondary": "7 days"}
        if provider == "Codex"
        else {
            "five_hour": "5 hours",
            "seven_day": "7 days",
            "spend_limit": "Spend limit",
        }
    )
    for field, name in fields.items():
        w = limits.get(field)
        if not isinstance(w, dict):
            continue
        value = w.get("used_percent", w.get("used_percentage"))
        reset = w.get("resets_at")
        if type(value) not in (float, int) or not 0 <= value <= 100:
            continue
        if type(reset) not in (int, float) or not 0 < reset < 32503680000:
            continue
        minutes = w.get("window_minutes")
        if minutes and minutes not in (300, 10080):
            name = f"{minutes} minutes"
        elif minutes:
            name = "5 hours" if minutes == 300 else "7 days"
        yield (provider, name), (stamp, value, reset)


def parse(path, provider):
    samples = {}
    limits = {}
    bad = 0
    previous = (0, 0, 0)
    model = "Unattributed"
    with path.open("rb") as f:
        for raw in f:
            if provider == "Codex":
                if b'"turn_context"' not in raw and b'"token_count"' not in raw:
                    continue
            elif b'"usage"' not in raw:
                continue
            try:
                row = json.loads(raw)
                kind = row.get("type")
                if kind == "turn_context" and provider == "Codex":
                    model = row["payload"].get("model") or "Unattributed"
                    continue
                if kind not in ("assistant", "event_msg"):
                    continue
                when = instant(row["timestamp"])
                stamp = when.timestamp()
                if provider == "Claude" and kind == "assistant":
                    msg = row["message"]
                    usage = msg.get("usage")
                    if not usage or msg.get("model") == "<synthetic>":
                        continue
                    model = msg.get("model") or "Unattributed"
                    key = msg.get("id") or row.get("requestId") or row["uuid"]
                    vals = (
                        usage.get("input_tokens", 0)
                        + usage.get("cache_creation_input_tokens", 0),
                        usage.get("cache_read_input_tokens", 0),
                        usage.get("output_tokens", 0),
                    )
                    if key in samples:
                        vals = tuple(max(a, b) for a, b in zip(vals, samples[key][2]))
                elif provider == "Codex" and kind == "event_msg":
                    payload = row["payload"]
                    if payload.get("type") != "token_count":
                        continue
                    quota = payload.get("rate_limits") or {}
                    if quota.get("limit_id") in ("codex", None):
                        limits.update(windows(quota, provider, stamp))
                    usage = (payload.get("info") or {}).get("total_token_usage")
                    if not usage:
                        continue
                    cache = usage.get("cached_input_tokens", 0)
                    total = (
                        usage["input_tokens"] - cache,
                        cache,
                        usage["output_tokens"],
                    )
                    if total == previous:
                        continue
                    if sum(total) < sum(previous):
                        previous = (0, 0, 0)
                    vals = tuple(max(0, n - p) for n, p in zip(total, previous))
                    previous = total
                    key = (stamp, total)
                else:
                    continue
                if not all(type(x) == int and x >= 0 for x in vals):
                    raise ValueError()
                samples[key] = (when.date(), model, vals)
            except (
                KeyError,
                AttributeError,
                TypeError,
                ValueError,
                OverflowError,
                OSError,
            ):
                bad += 1
    return samples, limits, bad


def history(cache, folder, roots=None):
    if roots is None:
        roots = {
            "Claude": [
                Path(os.getenv("CLAUDE_CONFIG_DIR", Path.home() / ".claude"))
                / "projects"
            ],
            "Codex": [
                Path(os.getenv("CODEX_HOME", Path.home() / ".codex")) / d
                for d in ("sessions", "archived_sessions")
            ],
        }
    days = defaultdict(Counter)
    seen = set()
    quotas = {}
    problems = 0
    files = set()
    for provider, dirs in roots.items():
        for root in dirs:
            for path in sorted(root.rglob("*.jsonl")):
                try:
                    if path.is_symlink() or not path.is_file():
                        continue
                    info = path.stat()
                    sig = (info.st_mtime_ns, info.st_size)
                    files.add(path)
                    if path not in cache or cache[path][0] != sig:
                        cache[path] = sig, parse(path, provider)
                    samples, limits, bad = cache[path][1]
                except OSError:
                    problems += 1
                    continue
                problems += bad
                for k, v in limits.items():
                    if k not in quotas or v[0] > quotas[k][0]:
                        quotas[k] = v
                for key, (day, model, values) in samples.items():
                    if (provider, key) in seen:
                        continue
                    seen.add((provider, key))
                    days[day, provider, model].update(
                        dict(zip(("input", "cache", "output"), values))
                    )
    for k in set(cache) - files:
        del cache[k]
    snap = folder / "claude-limits.json"
    if snap.is_file():
        try:
            s = json.loads(snap.read_text())
            quotas.update(windows(s["limits"], "Claude", float(s["at"])))
        except (ValueError, KeyError, TypeError, OSError, AttributeError):
            problems += 1
    return days, quotas, problems


def performance(db):
    sql = """SELECT coalesce(json_extract(r.payload_json,'$.modelSelection.model'),r.provider),
        r.status,coalesce(json_extract(r.payload_json,'$.startedAt'),r.requested_at),r.completed_at
        FROM orchestration_v2_projection_runs r JOIN orchestration_v2_projection_threads t ON r.thread_id=t.thread_id
        WHERE t.deleted_at IS NULL AND r.status IN ('completed','cancelled','interrupted','failed','rolled_back')"""
    groups = defaultdict(list)
    with closing(
        sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)
    ) as c:
        for model, status, start, end in c.execute(sql):
            try:
                dt = instant(start)
                duration = (instant(end).timestamp() - dt.timestamp()) if end else None
            except (ValueError, AttributeError):
                continue
            groups[dt.date(), model].append((status, duration))
    return groups


def trend(rows):
    completed = [d for s, d in rows if s == "completed" and d is not None and d >= 0]
    return (
        len(rows),
        sum(s == "completed" for s, _ in rows),
        sum(s == "failed" for s, _ in rows),
        median(completed) if completed else None,
    )


def period(n, today=None):
    end = today or date.today()
    return [end - timedelta(days=i) for i in reversed(range(n))]
