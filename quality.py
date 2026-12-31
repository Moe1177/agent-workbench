"""Lint new work and optionally mutation-test an isolated trusted TypeScript module."""

import argparse
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from lab.gate import main as lint


def mutate(source, test):
    lab = Path(__file__).resolve().parent / "lab"
    repo = Path.cwd()
    if not source.endswith(".ts") or not test.endswith(".test.ts"):
        raise SystemExit("Expected repo-relative module.ts and module.test.ts")
    for item in (source, test):
        if (
            Path(item).is_absolute()
            or not (repo / item).resolve().is_relative_to(repo)
            or not Path(item).is_file()
        ):
            raise SystemExit("Use existing repo-relative files within the checkout")
    output = lab / f"run-{time.time_ns()}.jsonl"
    with tempfile.TemporaryDirectory() as d:
        cases = Path(d) / "input.json"
        cases.write_text(
            json.dumps([["selected", ".", source[:-3], test[:-8]]]), encoding="utf8"
        )
        code = subprocess.call(
            [
                sys.executable,
                lab / "mutate.py",
                "--base",
                repo,
                "--ref",
                "WORKTREE",
                "--cases",
                cases,
                "--output",
                output,
            ]
        )
    print("Mutation evidence", output)
    if output.exists() and output.stat().st_size:
        run = json.loads(output.read_text(encoding="utf8"))
        for m in run["mutants"]:
            if m["state"] != "killed":
                print(
                    f"{source}:{m['line']} {m['state']} {m['before'][:100]!r} -> {m['after'][:100]!r}"
                )
    return code


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", nargs="?", default="HEAD")
    parser.add_argument("--mutate", nargs=2, metavar=("SOURCE", "TEST"))
    args = parser.parse_args()
    rc = lint(args.base)
    if args.mutate:
        rc = max(rc, mutate(*args.mutate))
    sys.exit(rc)
