"""Local attestations for independent review of an exact Git push range."""

import argparse
import json
import re
import shlex
import subprocess
import sys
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
    if data["base"] != base or data["head"] != head or not data["evidence"].strip():
        raise ValueError("Missing review evidence or incorrect range")
    if provider(data["author"]) == provider(data["reviewer"]):
        raise ValueError("Review requires a different provider")


def record(args):
    head = object_id(args.head)
    base = "0" * len(head) if args.base == "NEW" else object_id(args.base)
    data = dict(
        base=base,
        head=head,
        author=provider(args.author),
        reviewer=provider(args.reviewer),
        evidence=args.evidence,
    )
    validate(data, base, head)
    path = receipt(base, head)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf8")
    print("Recorded independent review for", base, head)


def check(lines):
    for line in lines:
        _, head, ref, base = line.split()
        if not head.strip("0"):
            continue
        path = receipt(base, head)
        if not path.is_file():
            raise ValueError(f"Independent review required for {ref} {base}..{head}")
        validate(json.loads(path.read_text(encoding="utf8")), base, head)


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
    args = parser.parse_args()
    try:
        if args.action == "record":
            record(args)
        elif args.action == "check":
            check(sys.stdin)
        else:
            install()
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
