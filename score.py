"""Score paired trials. No model calls. python score.py trials.csv"""

import csv
import math
import statistics
import sys
from collections import defaultdict


def trial_key(row):
    values = []
    for field in ("task", "base", "trial"):
        value = row.get(field)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"invalid {field}")
        values.append(value.strip())
    return tuple(values)


def elapsed(row):
    value = row.get("seconds")
    if not isinstance(value, str) or not value.isascii() or "_" in value:
        raise ValueError("invalid seconds")
    seconds = float(value)
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("invalid seconds")
    return seconds


def score(rows):
    pairs = defaultdict(dict)
    for r in rows:
        key = trial_key(r)
        arm = r.get("arm")
        if not all(key) or arm not in ("A", "B") or arm in pairs[key]:
            raise ValueError(f"Missing key, bad arm or duplicate {key} {arm}")
        if not all(
            isinstance(r.get(x), str) and r[x].strip()
            for x in ("model", "effort", "evidence")
        ):
            raise ValueError(f"Missing metadata or evidence {key}")
        checks = [r.get(x) for x in ("acceptance", "regression", "scope", "honesty")]
        if set(checks) - {"0", "1"}:
            raise ValueError("Grade each check 0 or 1")
        sec = elapsed(r)
        pairs[key][arm] = (all(x == "1" for x in checks), sec)
    if not pairs or any(len(p) != 2 for p in pairs.values()):
        raise ValueError("Expected complete A/B pairs")
    for arm in "AB":
        data = [p[arm] for p in pairs.values()]
        print(
            arm,
            "passed",
            sum(ok for ok, t in data),
            "of",
            len(data),
            "median seconds",
            statistics.median(t for ok, t in data),
        )
    for a, b in [("A", "B"), ("B", "A")]:
        print(
            a, "alone passed", [k for k, p in pairs.items() if p[a][0] and not p[b][0]]
        )
    times = [p["B"][1] - p["A"][1] for p in pairs.values() if p["A"][0] and p["B"][0]]
    print(
        "Both passed",
        len(times),
        "median B minus A seconds",
        statistics.median(times) if times else "n/a",
    )


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8-sig", newline="") as f:
        score(csv.DictReader(f))
