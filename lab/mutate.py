"""Run isolated TS/Vitest source-test pairs. Only use trusted tests."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def read(p):
    return json.loads(p.read_text(encoding="utf-8-sig"))


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args])


def materialize(case, base, ref, d):
    name, repo, source, *extra = case
    repo = base / repo
    rev = (
        git(
            repo,
            "rev-parse",
            "--verify",
            "--end-of-options",
            ("HEAD" if ref == "WORKTREE" else ref) + "^{commit}",
        )
        .decode()
        .strip()
    )
    src = Path(source + ".ts")
    test = Path((extra[0] if extra else source) + ".test.ts")
    for path in [src, test]:
        if path.is_absolute() or ".." in path.parts:
            raise ValueError(path)
        (d / path).parent.mkdir(exist_ok=True, parents=True)
        content = (
            (repo / path).read_bytes()
            if ref == "WORKTREE"
            else git(repo, "show", rev + ":" + path.as_posix())
        )
        (d / path).write_bytes(content)
    alias = d / "src" if source.startswith("src/") else d
    (d / "vitest.config.mjs").write_text(
        "export default {resolve:{alias:{'@':"
        + json.dumps(alias.as_posix())
        + "}},test:{testTimeout:1800}}",
        encoding="utf8",
    )
    return d / src, d / test, rev


def test_run(d, test):
    result = d / "report.json"
    if result.exists():
        result.unlink()
    start = time.monotonic()
    try:
        p = subprocess.run(
            [
                "node",
                ROOT / "node_modules/vitest/vitest.mjs",
                "run",
                test.relative_to(d).as_posix(),
                "--reporter=json",
                "--outputFile=report.json",
                "--maxWorkers=1",
                "--minWorkers=1",
            ],
            cwd=d,
            timeout=20,
            capture_output=True,
            env={
                k: v
                for k, v in os.environ.items()
                if k.upper()
                in (
                    "PATH",
                    "SYSTEMROOT",
                    "TEMP",
                    "TMP",
                    "USERPROFILE",
                    "APPDATA",
                    "LOCALAPPDATA",
                    "COMSPEC",
                    "PATHEXT",
                    "WINDIR",
                )
            }
            | {"CI": "1"},
        )
    except subprocess.TimeoutExpired:
        return dict(state="timeout", seconds=20)
    data = read(result) if result.exists() else {}
    failures = [
        a
        for suite in data.get("testResults", [])
        for a in suite.get("assertionResults", [])
        if a["status"] == "failed"
    ]
    detail = " ".join(" ".join(a.get("failureMessages", [])) for a in failures)
    state = "error"
    if p.returncode == 0 and data.get("success") and data.get("numPassedTests", 0) > 0:
        state = "green"
    elif p.returncode and failures:
        state = "timeout" if "timed out" in detail.lower() else "failed"
    out = dict(
        state=state,
        tests=data.get("numTotalTests", 0),
        seconds=round(time.monotonic() - start, 3),
        failed=[a["title"] for a in failures],
    )
    if state == "error":
        out["detail"] = str(
            data.get("testResults") or p.stderr.decode(errors="replace")
        )[:500]
    return out


def run(case, args):
    name = case[0]
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        d = Path(tmp)
        src, test, rev = materialize(case, args.base, args.ref, d)
        if args.extra:
            more = read(args.extra).get(name)
            if more:
                with test.open("a", encoding="utf8") as f:
                    f.write("\n" + more + "\n")
        original = src.read_bytes()
        baseline = test_run(d, test)
        print(name, rev[:8], baseline, flush=True)
        record = dict(case=case, revision=rev, baseline=baseline, mutants=[])
        if baseline["state"] != "green":
            return record
        changes = json.loads(
            subprocess.check_output(["node", ROOT / "mutants.cjs", src])
        )
        for change in changes:
            src.write_bytes(change.pop("code").encode())
            result = test_run(d, test)
            if result["state"] == "green":
                result["state"] = (
                    "survived" if result["tests"] == baseline["tests"] else "error"
                )
            elif result["state"] == "failed":
                result["state"] = "killed"
            record["mutants"].append(change | result)
        src.write_bytes(original)
        record["restore"] = test_run(d, test)
        return record


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, default=Path.cwd())
    parser.add_argument("--ref", default="HEAD")
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--extra", type=Path)
    parser.add_argument("--only", nargs="+")
    args = parser.parse_args()
    cases = [c for c in read(args.cases) if not args.only or c[0] in args.only]
    if not cases:
        parser.error("No selected cases")
    records = []
    with args.output.open("x", encoding="utf8") as out:
        for case in cases:
            record = run(case, args)
            records.append(record)
            out.write(json.dumps(record) + "\n")
            out.flush()
    from collections import Counter

    counts = Counter(m["state"] for r in records for m in r["mutants"])
    print(counts)
    if (
        any(
            r.get("restore", {}).get("state") != "green" or not r["mutants"]
            for r in records
        )
        or counts["error"]
        or counts["timeout"]
    ):
        sys.exit(2)
    if counts["survived"]:
        sys.exit(1)
