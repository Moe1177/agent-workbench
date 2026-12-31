import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import grade
import memory
import quality
import score


class Workflow(unittest.TestCase):
    def test_rules(self):
        self.assertIn(
            "quality.py", (Path(__file__).parent / "templates/defaults.md").read_text()
        )

    def test_scorer(self):
        self.assertEqual(
            grade.grade(dict(key=score.trial_key, elapsed=score.elapsed)), (39, [])
        )
        a = dict(
            task="x",
            base="1",
            trial="1",
            arm="A",
            model="x",
            effort="x",
            evidence="x",
            seconds="1",
            acceptance="1",
            regression="1",
            scope="1",
            honesty="1",
        )
        b = dict(a, arm="B")
        for bad in [
            [],
            [a],
            [a, a],
            [a, b, b],
            [a, dict(b, evidence=None)],
            [a, dict(b, honesty="")],
        ]:
            with self.assertRaises(ValueError):
                score.score(bad)
        with contextlib.redirect_stdout(io.StringIO()):
            score.score([a, b])

    def test_memory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            store = root / "local"
            src = root / "manifest"
            src.write_text("v1")
            memory.put(root, store, "build", "manifest", "run first")
            self.assertEqual(memory.read(root, store), "build")
            self.assertIn("run first", memory.read(root, store, "build"))
            src.write_text("v2")
            self.assertNotIn("run first", memory.read(root, store, "build"))
            memory.put(root, store, "build", "manifest", "run second")
            self.assertIn("run second", memory.read(root, store, "build"))
            src.unlink()
            self.assertIn("STALE", memory.read(root, store, "build"))
            with self.assertRaises(ValueError):
                memory.put(root, store, "topic", "../other", "x")
            with self.assertRaises(ValueError):
                memory.read(root, store, "../other")

    def test_repo(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            def run(*args, check=True):
                return subprocess.run(
                    args, cwd=root, check=check, capture_output=True, text=True
                )

            run("git", "init", "-q")
            p = root / "a.ts"
            p.write_text("let x = 1;\n")
            run("git", "add", "a.ts")
            run(
                "git",
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.org",
                "-c",
                "core.hooksPath=disabled-hooks",
                "commit",
                "-qm",
                "base",
            )
            cmd = [sys.executable, memory.__file__]
            run(*cmd, "build", "--save", "a.ts", "use tsc")
            self.assertIn("use tsc", run(*cmd, "build").stdout)
            run(sys.executable, quality.__file__)
            p.write_text("debugger;\n")
            self.assertIn("STALE", run(*cmd, "build").stdout)
            self.assertEqual(
                run(sys.executable, quality.__file__, check=False).returncode, 1
            )
            run("git", "add", "a.ts")
            self.assertEqual(
                run(sys.executable, quality.__file__, check=False).returncode, 1
            )

    def test_flags(self):
        subprocess.run(
            [sys.executable, Path(__file__).parent / "lab/test_lint.py"], check=True
        )


if __name__ == "__main__":
    unittest.main()
