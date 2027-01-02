import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import review_gate

GATE = str(Path(review_gate.__file__).resolve())


class Limits(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.git("init", "-q", "--template=", "-b", "fix/sample")
        self.commit("base")
        self.head = self.git("rev-parse", "HEAD").strip()

    def git(self, *args):
        return subprocess.run(
            ["git", *args], cwd=self.root, check=True, capture_output=True, text=True
        ).stdout

    def commit(self, message):
        who = ["-c", "user.name=T", "-c", "user.email=t@example.org"]
        self.git(*who, "commit", "-q", "--allow-empty", "-m", message)

    def gate(self, *args, stdin=None):
        return subprocess.run(
            [sys.executable, GATE, *args],
            cwd=self.root,
            input=stdin,
            capture_output=True,
            text=True,
        )

    def blocked(self, *causes):
        return self.gate("round", "--reviewer", "codex", "--cause", *causes).stdout

    def approve(self, head):
        review = ["--author", "claude", "--reviewer", "codex", "--evidence", "task 1"]
        return self.gate("record", "--base", "NEW", "--head", head, *review, "--approved")

    def push(self):
        ref = "refs/heads/fix/sample"
        return self.gate("check", stdin=f"{ref} {self.head} {ref} {'0' * 40}\n")

    def test_two_blocking_rounds_stop_until_the_user_decides(self):
        self.assertNotIn("STOP", self.blocked("rounding"))
        self.assertIn("STOP", self.blocked("stale-link"))
        self.assertNotIn("STOP", self.gate("decide", "--quote", "B, one more").stdout)
        self.assertIn("STOP", self.blocked("another"))

    def test_a_shared_cause_is_named_at_once(self):
        out = self.blocked("rejection-storage", "rejection-storage")
        self.assertIn("Same cause twice", out)
        self.assertNotIn("STOP", out)
        self.assertIn("rejection-storage", self.blocked("rejection-storage"))

    def test_an_approval_starts_the_count_again(self):
        self.blocked("one")
        done = self.approve("HEAD")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("STOP", self.blocked("two"))
        self.assertEqual(self.push().returncode, 0)

    def test_only_the_approved_branch_starts_again(self):
        self.git("branch", "fix/other")
        self.commit("more")
        self.blocked("one")
        self.assertIn("STOP", self.blocked("two"))
        self.assertEqual(self.approve("HEAD~1").returncode, 0)
        self.assertIn("STOP", self.gate("rounds").stdout)
        self.git("switch", "-q", "fix/other")
        self.assertEqual(self.approve("fix/sample").returncode, 0)
        self.git("switch", "-q", "fix/sample")
        self.assertNotIn("STOP", self.gate("rounds").stdout)

    def test_a_waiver_passes_and_says_so(self):
        waive = ["waive", "--base", "NEW", "--head", "HEAD", "--author", "claude"]
        self.assertNotEqual(self.push().returncode, 0)
        empty = self.gate(*waive, "--quote", " ", "--follow-up", "#1")
        self.assertNotEqual(empty.returncode, 0)
        self.assertNotEqual(self.push().returncode, 0)
        self.gate(*waive, "--quote", "merge it", "--follow-up", "issue 1")
        push = self.push()
        self.assertEqual(push.returncode, 0, push.stderr)
        self.assertIn("waived by the user", push.stderr)


if __name__ == "__main__":
    unittest.main()
