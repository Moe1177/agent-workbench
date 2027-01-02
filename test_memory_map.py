import hashlib
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

import memory_map


class MemoryMap(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.repo = self.home / "code"
        self.claude, self.codex = self.home / "claude", self.home / "codex"
        self.shelf = (
            self.claude / "projects" / memory_map.encoded(self.repo) / "memory"
        )
        for folder in (self.repo, self.codex, self.shelf):
            folder.mkdir(parents=True)
        for rules in (self.claude / "CLAUDE.md", self.codex / "AGENTS.md"):
            rules.write_text("rules")

    def scan(self):
        return memory_map.scan(
            [("Demo", self.repo)], self.home, self.claude, self.codex
        )

    def problems(self):
        data = self.scan()
        files = data["shared"] + [f for s in data["shelves"] for f in s["files"]]
        return {(f["file"], p["kind"]) for f in files for p in f["problems"]}

    def topic(self, name, text=""):
        (self.shelf / f"{name}.md").write_text(
            f'---\nname: {name}-title\ndescription: "About {name}"\n'
            f"metadata:\n  node_type: memory\n  type: feedback\n---\n{text}"
        )

    def test_healthy_shelf(self):
        self.topic("one", "See [[two-title]] and [[two|that]]. Shell: `[[ -f x ]]`.")
        self.topic("two")
        (self.shelf / "MEMORY.md").write_text(
            "- [One](one.md) - a\n- [Two](./two.md) - b\n- [Web](https://example.org/x.md)"
        )
        self.assertEqual(self.problems(), set())
        (shelf,) = [s for s in self.scan()["shelves"] if s["files"]]
        one = next(f for f in shelf["files"] if f["file"] == "one.md")
        self.assertEqual(shelf["name"], "Demo")
        self.assertEqual((one["about"], one["kind"]), ("About one", "feedback"))
        self.assertEqual(one["links"], [str(self.shelf / "two.md")])

    def test_catalog_problems(self):
        self.topic("one", "See [[never-written]].")
        self.topic("orphan")
        (self.shelf / "MEMORY.md").write_text("- [One](one.md)\n- [Gone](gone.md)")
        self.assertEqual(
            self.problems(),
            {("one.md", "broken"), ("orphan.md", "unlisted"), ("MEMORY.md", "dead")},
        )

    def test_shared_rules(self):
        (self.codex / "AGENTS.md").write_text("other rules")
        self.assertEqual(
            self.problems(), {("CLAUDE.md", "differs"), ("AGENTS.md", "differs")}
        )
        (self.codex / "AGENTS.md").unlink()
        self.assertEqual(self.problems(), {("AGENTS.md", "missing")})

    def test_decisions(self):
        subprocess.run(["git", "init", "-q", "--template=", self.repo], check=True)
        store = self.repo / ".git/ai-workflow"
        store.mkdir()
        source = self.repo / "ci.yml"
        source.write_bytes(b"v1")
        note = dict(date="2026-01-01", source="ci.yml", decision="Pin it")
        note["digest"] = hashlib.sha256(b"v1").hexdigest()
        (store / "pin.json").write_text(json.dumps(note))
        (store / "lint-allow.json").write_text("{}")
        self.assertEqual(self.problems(), set())
        source.write_bytes(b"v2")
        (store / "odd.json").write_text("[]")
        self.assertEqual(
            self.problems(), {("pin.json", "stale"), ("odd.json", "unreadable")}
        )
        (shelf,) = [s for s in self.scan()["shelves"] if s["files"]]
        pin = next(f for f in shelf["files"] if f["file"] == "pin.json")
        self.assertEqual(pin["text"], "Pin it")
        self.assertIn("may still be true", pin["problems"][0]["text"])
        source.unlink()
        self.assertIn(("pin.json", "stale"), self.problems())

    def test_empty(self):
        data = memory_map.scan([], self.home, self.home / "none", self.home / "none")
        self.assertEqual((data["shelves"], data["docs"]), ([], []))
