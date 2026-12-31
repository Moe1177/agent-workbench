import io
import json
import os
import re
import subprocess
import sys
import tokenize
from pathlib import Path

from . import architecture

ROOT = Path(__file__).resolve().parent
JS = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts"}


def git(*args):
    return subprocess.check_output(["git", *args]).decode("utf8", "surrogateescape")


def ranges_for(base, path):
    diff = git("diff", "--no-ext-diff", "--no-textconv", "-U0", base, "--", path)
    for start, size in re.findall(
        r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", diff, re.M
    ):
        if size != "0":
            yield [int(start), int(start) + int(size or 1) - 1]


def python_findings(path, ranges):
    data = Path(path).read_bytes()
    try:
        tokens = list(tokenize.tokenize(io.BytesIO(data).readline))
    except (SyntaxError, tokenize.TokenError, IndentationError) as exc:
        yield f"{path} syntax {exc}"
        return
    for t in tokens:
        if not any(a <= t.start[0] <= b for a, b in ranges):
            continue
        if t.type == tokenize.COMMENT:
            if re.search(
                r"coding[:=]|^#!|SPDX-License-Identifier:|@license|https?://", t.string
            ):
                continue
            yield f"{path}:{t.start[0]} comment: encode constraints in tests, remove narration or review the directive."
        if t.type == tokenize.NAME and t.string in ("breakpoint", "set_trace"):
            yield f"{path}:{t.start[0]} debug: remove debugger."


def main(base="HEAD", audit=False):
    os.chdir(git("rev-parse", "--show-toplevel").strip())
    os.environ["GIT_LITERAL_PATHSPECS"] = "1"
    rev = git("rev-parse", "--verify", "--end-of-options", base + "^{commit}").strip()
    rc = subprocess.run(
        ["git", "diff", "--no-ext-diff", "--no-textconv", "--check", rev, "--"]
    ).returncode
    changed = (
        git("ls-files", "-z")
        if audit
        else git(
            "diff",
            "--no-ext-diff",
            "--no-textconv",
            "--no-renames",
            "--name-only",
            "--diff-filter=AMT",
            "-z",
            rev,
            "--",
        )
    )
    new = set(git("ls-files", "--others", "--exclude-standard", "-z").split("\0")) - {
        ""
    }
    settings = (
        Path(git("rev-parse", "--git-common-dir").strip())
        / "ai-workflow/lint-allow.json"
    )
    allow = (
        json.loads(settings.read_text(encoding="utf-8-sig"))
        if settings.is_file()
        else {}
    )
    findings = []
    jobs = []
    lines = {}
    for p in sorted((set(changed.split("\0")) | new) - {""}):
        path = Path(p)
        if path.suffix not in JS | {".py"} or not path.is_file():
            continue
        if path.is_symlink() or not path.resolve().is_relative_to(Path.cwd()):
            continue
        ranges = [[1, 10**9]] if audit or p in new else list(ranges_for(rev, p))
        if not ranges:
            continue
        lines[p] = ranges
        if path.suffix == ".py":
            findings.extend(python_findings(p, ranges))
        else:
            rules = allow.get(p, {})
            accepted = [
                k
                for k, v in rules.items()
                if k in ("effect", "timer", "comment")
                and isinstance(v, str)
                and v.strip()
            ]
            jobs.append(dict(path=p, ranges=ranges, allow=accepted))
    if jobs:
        result = subprocess.run(
            ["node", ROOT / "lint.cjs"],
            input=json.dumps(jobs).encode(),
            stdout=subprocess.PIPE,
            check=True,
        )
        for item in json.loads(result.stdout):
            findings.append("{path}:{line} {rule}: {message}".format(**item))
    lint_count = len(findings)
    if lines:
        tracked = set(git("ls-files", "-z").split("\0")) - {""}
        findings.extend(architecture.analyze(tracked | new, lines, allow))
    if len(findings) > lint_count:
        findings = findings[lint_count:] + findings[:lint_count]
    try:
        import time

        log = ROOT.parent / "local"
        log.mkdir(exist_ok=True, parents=True)
        with (log / "checks.jsonl").open("a", encoding="utf8") as f:
            print(
                json.dumps(
                    dict(
                        at=time.time(),
                        project=Path.cwd().name,
                        files=len(lines),
                        lint=lint_count,
                        architecture=len(findings) - lint_count,
                        ok=not (rc or findings),
                    )
                ),
                file=f,
            )
    except OSError:
        print("Could not record local check summary.", file=sys.stderr)
    for item in findings[:30]:
        print(item)
    print(
        f"{len(findings)} lint findings. Tracked diff and nonignored new JS/TS/Python files included. Run project tests separately."
    )
    return rc or int(bool(findings))
