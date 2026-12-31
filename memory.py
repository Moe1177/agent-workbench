"""Project memory shared by local worktrees. Run from a repository."""

import argparse
import datetime
import hashlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path


def git(*args):
    return Path(
        subprocess.check_output(["git", "rev-parse", *args], text=True).strip()
    ).resolve()


def location():
    return git("--show-toplevel"), git("--git-common-dir") / "ai-workflow"


def evidence(root, path):
    p = (root / path).resolve()
    rel = p.relative_to(root).as_posix()
    if ".git" in p.relative_to(root).parts or p.name.startswith(".env"):
        raise ValueError("Use a non-sensitive project source")
    return rel, hashlib.sha256(p.read_bytes()).hexdigest()


def put(root, store, topic, source, note):
    if not re.fullmatch("[a-z0-9][a-z0-9-]{0,63}", topic):
        raise ValueError("Use a short lowercase slug")
    if len(note) > 800 or not note.strip() or "\n" in note:
        raise ValueError("Use one short decision")
    rel, digest = evidence(root, source)
    store.mkdir(parents=True, exist_ok=True)
    data = dict(
        date=str(datetime.date.today()), source=rel, digest=digest, decision=note
    )
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf8", dir=store, delete=False
    ) as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(f.name, store / (topic + ".json"))


def read(root, store, topic=None):
    if topic is None:
        return "\n".join(sorted(p.stem for p in store.glob("*.json"))) or "No decisions"
    if not re.fullmatch("[a-z0-9][a-z0-9-]{0,63}", topic):
        raise ValueError("Invalid topic")
    data = json.loads((store / (topic + ".json")).read_text(encoding="utf8"))
    try:
        valid = evidence(root, data["source"])[1] == data["digest"]
    except (OSError, ValueError):
        valid = False
    status = (
        data["decision"]
        if valid
        else "STALE - inspect current source before replacing note"
    )
    return f"{data['date']} | {data['source']} | {status}"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("topic", nargs="?")
    parser.add_argument("--save", nargs=2, metavar=("SOURCE", "DECISION"))
    a = parser.parse_args()
    if a.save and not a.topic:
        parser.error("topic required")
    try:
        root, store = location()
        if a.save:
            put(root, store, a.topic, *a.save)
        print(read(root, store, a.topic))
    except (OSError, ValueError, subprocess.CalledProcessError) as e:
        parser.error(str(e))
