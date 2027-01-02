"""Local attestations for independent review of an exact Git push range."""

import argparse
import json
import re
import shlex
import subprocess
import sys
from collections import Counter
from pathlib import Path

ALIASES = {
    "claude": "anthropic",
    "claudeagent": "anthropic",
    "codex": "openai",
    "chatgpt": "openai",
    "gemini": "google",
    "grok": "xai",
}


def provider(name):
    key = name.strip().lower()
    if not re.fullmatch("[a-z0-9][a-z0-9_-]*", key):
        raise ValueError("Use the provider organization name")
    return ALIASES.get(key, key)


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def object_id(ref):
    return git("rev-parse", "--verify", "--end-of-options", ref + "^{object}")


def directory():
    return Path(git("rev-parse", "--git-common-dir")).resolve()


def receipt(base, head):
    if not all(re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", s) for s in (base, head)):
        raise ValueError("Expected full Git object IDs")
    return directory() / "ai-workflow" / "reviews" / f"{base}-{head}.json"


def validate(data, base, head):
    if data["base"] != base or data["head"] != head:
        raise ValueError("Incorrect range")
    if waiver := data.get("waiver"):
        if not (waiver["quote"].strip() and waiver["follow_up"].strip()):
            raise ValueError("A waiver needs the user's words and a follow-up")
        return
    if not data["evidence"].strip():
        raise ValueError("Missing review evidence")
    if provider(data["author"]) == provider(data["reviewer"]):
        raise ValueError("Review requires a different provider")


def save(args, **details):
    head = object_id(args.head)
    base = "0" * len(head) if args.base == "NEW" else object_id(args.base)
    data = dict(base=base, head=head, author=provider(args.author), **details)
    validate(data, base, head)
    path = receipt(base, head)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf8")
    return base, head


def record(args):
    done = save(args, reviewer=provider(args.reviewer), evidence=args.evidence)
    tips = ["--points-at", done[1], "--format=%(refname:lstrip=2)", "refs/heads"]
    for branch in git("for-each-ref", *tips).splitlines():
        add_round(branch, {"approved": done[1]})
    print("Recorded independent review for", *done)


def waive(args):
    waiver = {"quote": args.quote, "follow_up": args.follow_up}
    print(
        "Recorded the user's waiver, not an approval, for", *save(args, waiver=waiver)
    )


def rounds_path(branch):
    return (
        directory() / "ai-workflow" / "rounds" / (branch.replace("/", "__") + ".json")
    )


def rounds(branch):
    path = rounds_path(branch)
    return json.loads(path.read_text(encoding="utf8")) if path.is_file() else []


def add_round(branch, item):
    path = rounds_path(branch)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([*rounds(branch), item], indent=1), encoding="utf8")


def blocking(log):
    """The blocking rounds since the last approval or decision, and how many are allowed."""
    found, limit = [], 2
    for item in log:
        if "blocked" in item:
            found.append(item)
        else:
            found, limit = [], 1 if "decision" in item else 2
    return found, limit


def repeated(found):
    causes = Counter(cause for item in found for cause in item["blocked"])
    return sorted(cause for cause, times in causes.items() if times > 1)


def stop_reason(log):
    found, limit = blocking(log)
    if len(found) < limit:
        return None
    causes = repeated(found)
    shared = f" They share a cause: {', '.join(causes)}." if causes else ""
    return (
        f"{len(found)} blocking review round(s).{shared} Stop patching. Ask the user to "
        "choose: fix the cause, merge with an issue, or one more round. Then record their "
        "answer with review_gate.py decide"
    )


def log_round(args):
    branch = git("branch", "--show-current")
    if not branch:
        raise ValueError("Run this from the branch under review")
    if args.action == "decide":
        if not args.quote.strip():
            raise ValueError("Quote what the user decided")
        add_round(branch, {"decision": args.quote})
    elif args.action == "round":
        item = {"head": object_id(args.head), "blocked": args.cause}
        add_round(branch, item | {"reviewer": provider(args.reviewer)})
    log = rounds(branch)
    found, limit = blocking(log)
    print(f"{branch}: {len(found)} of {limit} blocking rounds used")
    if causes := repeated(found):
        print("Same cause twice, fix the cause and not each case:", ", ".join(causes))
    if reason := stop_reason(log):
        print("STOP:", reason)


def check(lines):
    for line in lines:
        _, head, ref, base = line.split()
        if not head.strip("0"):
            continue
        path = receipt(base, head)
        if not path.is_file():
            raise ValueError(f"Independent review required for {ref} {base}..{head}")
        data = json.loads(path.read_text(encoding="utf8"))
        validate(data, base, head)
        if waiver := data.get("waiver"):
            print(
                f"Review waived by the user for {ref}. Follow-up: {waiver['follow_up']}",
                file=sys.stderr,
            )


def install():
    if (
        subprocess.run(
            ["git", "config", "--get", "core.hooksPath"], stdout=subprocess.DEVNULL
        ).returncode
        != 1
    ):
        raise ValueError(
            "Custom hooks path. Integrate check into the existing pre-push hook."
        )
    hook = directory() / "hooks" / "pre-push"
    hook.parent.mkdir(parents=True, exist_ok=True)
    command = shlex.join(
        [Path(sys.executable).as_posix(), Path(__file__).resolve().as_posix(), "check"]
    )
    with hook.open("x", encoding="utf8", newline="\n") as f:
        f.write("#!/bin/sh\nexec " + command + "\n")
    hook.chmod(0o755)
    print("Installed", hook)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("install-hook")
    sub.add_parser("check")
    form = sub.add_parser("record")
    for key in ("base", "head", "author", "reviewer", "evidence"):
        form.add_argument("--" + key, required=True)
    form.add_argument("--approved", action="store_true", required=True)
    form = sub.add_parser("waive", help="The user chose to go on without approval")
    for key in ("base", "head", "author", "quote", "follow-up"):
        form.add_argument("--" + key, required=True)
    form = sub.add_parser("round", help="Log a review that found blockers")
    form.add_argument("--head", default="HEAD")
    form.add_argument("--reviewer", required=True)
    form.add_argument("--cause", required=True, nargs="+", help="One slug per blocker")
    form = sub.add_parser("decide", help="The user's choice after the limit")
    form.add_argument("--quote", required=True)
    sub.add_parser("rounds", help="Show where the branch stands")
    args = parser.parse_args()
    try:
        if args.action == "record":
            record(args)
        elif args.action == "waive":
            waive(args)
        elif args.action == "check":
            check(sys.stdin)
        elif args.action == "install-hook":
            install()
        else:
            log_round(args)
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        subprocess.CalledProcessError,
    ) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
