"""Receive Claude Code status-line JSON on stdin. Emit no status-line text."""

import json
import os
import sys
import tempfile
import time
from pathlib import Path

from metrics import windows


def capture(raw, folder):
    now = time.time()
    limits = json.loads(raw).get("rate_limits") or {}
    clean = {}
    for key in ("five_hour", "seven_day", "spend_limit"):
        for _, (_, value, reset) in windows({key: limits.get(key)}, "Claude", now):
            clean[key] = {"used_percentage": value, "resets_at": reset}
    if not clean:
        return
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=folder, delete=False) as f:
        json.dump(dict(at=now, limits=clean), f)
    os.replace(f.name, folder / "claude-limits.json")


if __name__ == "__main__":
    raw = sys.stdin.buffer.read()
    if "--fields" in sys.argv:
        data = json.loads(raw)
        for value in (
            (data.get("workspace") or {}).get("current_dir") or data.get("cwd"),
            (data.get("model") or {}).get("display_name"),
            (data.get("context_window") or {}).get("remaining_percentage"),
        ):
            print(
                ""
                if value is None
                else "".join(c for c in str(value) if c.isprintable())
            )
    try:
        capture(raw, Path(__file__).resolve().parent / "local")
    except (OSError, AttributeError, ValueError, TypeError):
        pass
