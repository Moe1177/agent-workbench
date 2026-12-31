"""Compact diagnostics. Does not read conversation history."""

import re
import sys
from pathlib import Path


def summary(p):
    text = p.read_text(encoding="utf8")
    total = re.search(r"\*\*Tokens:\*\* (\S+)", text)[1]
    rows = {
        x.split("|")[1].strip(): x.split("|")[2].strip()
        for x in text.split("### MCP Tools")[0].splitlines()
        if x.startswith("| ")
    }
    skills = text.split("### Skills\n", 1)[1]
    n = sum(
        x.startswith("| vercel:") and "Plugin (vercel)" in x
        for x in skills.splitlines()
    )
    return f"{p.name}: total {total}, memory {rows['Memory files']}, skills {rows['Skills']}, Vercel {n}, messages {rows['Messages']}, active MCP {rows['MCP tools']}"


if __name__ == "__main__":
    for name in sys.argv[1:]:
        p = Path(name)
        report = summary(p)
        print(
            report,
            f"({p.stat().st_size} raw bytes to {len(report.encode())} summary bytes)",
        )
