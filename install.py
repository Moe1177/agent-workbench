"""Install in a fresh profile. Existing workflow tools are never overwritten."""

import argparse
import shutil
import subprocess
import tempfile
from pathlib import Path

SOURCE = Path(__file__).resolve().parent
TOOLS = [
    "activity.py",
    "agent_health.py",
    "review_gate.py",
    "dashboard.py",
    "metrics.py",
    "claude_limits.py",
    "memory_map.py",
    "context_report.py",
    "measure.py",
    "memory.py",
    "quality.py",
    "score.py",
    "trials.csv",
    "README.md",
    "RESULTS.md",
    "BENCHMARK.md",
    "templates/defaults.md",
    *["ui/" + x for x in ("index.html", "app.css", "app.js", "icon.svg", "adapters/server.js")],
    *[
        "lab/" + x
        for x in (
            "architecture.py",
            "gate.py",
            "graph.cjs",
            "lint.cjs",
            "mutate.py",
            "mutants.cjs",
            "package.json",
            "package-lock.json",
        )
    ],
]


def install(home, instructions=False):
    target = home / ".ai-workflow"
    if target.exists():
        raise SystemExit(f"{target} already exists. See README for manual upgrades.")
    npm = shutil.which("npm")
    if not npm:
        raise SystemExit("Install Node.js with npm first.")
    with tempfile.TemporaryDirectory(dir=home) as tmp:
        stage = Path(tmp) / "workflow"
        for name in TOOLS:
            dest = stage / name
            dest.parent.mkdir(exist_ok=True, parents=True)
            shutil.copy2(SOURCE / name, dest)
        subprocess.run(
            [
                npm,
                "ci",
                "--include=optional",
                "--ignore-scripts",
                "--no-audit",
                "--no-fund",
            ],
            cwd=stage / "lab",
            check=True,
        )
        subprocess.run(
            ["node", "node_modules/vitest/vitest.mjs", "--version"],
            cwd=stage / "lab",
            check=True,
        )
        stage.rename(target)
    if instructions:
        for name in (".claude/CLAUDE.md", ".codex/AGENTS.md"):
            file = home / name
            file.parent.mkdir(exist_ok=True)
            try:
                with file.open("xb") as out:
                    out.write((target / "templates/defaults.md").read_bytes())
            except FileExistsError:
                print("Preserved existing instructions", file)
    print("Installed", target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--instructions",
        action="store_true",
        help="Also create missing personal Codex and Claude instruction files",
    )
    install(Path.home(), parser.parse_args().instructions)
