import shutil
import subprocess
import unittest
from pathlib import Path


class Page(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node is not installed")
    def test_page(self):
        script = Path(__file__).with_name("test_ui.js")
        done = subprocess.run(
            ["node", "--test", script], capture_output=True, encoding="utf8"
        )
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
