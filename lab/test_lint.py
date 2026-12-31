import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


class Lint(unittest.TestCase):
    def test_diff(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)

            def call(*cmd):
                return subprocess.run(cmd, cwd=root, capture_output=True, text=True)

            def check(expected):
                r = call(sys.executable, HERE.parent / "quality.py")
                self.assertEqual(r.returncode, expected, r.stdout + r.stderr)
                return r.stdout

            self.assertEqual(call("git", "init", "-q").returncode, 0)
            f = root / "legacy.ts"
            f.write_text("useEffect(fn)\n")
            call("git", "add", "legacy.ts")
            r = call(
                "git",
                "-c",
                "user.email=check@example.org",
                "-c",
                "user.name=Check",
                "-c",
                "core.hooksPath=disabled-hooks",
                "commit",
                "-qm",
                "base",
            )
            self.assertEqual(r.returncode, 0, r.stderr)
            f.write_text('useEffect(fn)\nconst x = "setTimeout()"\n')
            check(0)
            new = root / "new file.tsx"
            new.write_text("setTimeout(fn, 10)\n")
            self.assertIn("timer:", check(1))
            overrides = root / ".git/ai-workflow"
            overrides.mkdir()
            (overrides / "lint-allow.json").write_text(
                json.dumps({new.name: {"timer": "reviewed boundary"}})
            )
            check(0)
            new.write_text("// next agent: keep this\nsetTimeout(fn, 10)\n")
            self.assertIn("handoff:", check(1))
            new.write_text("const x = 1\n")
            (root / "test.py").write_text(
                'x = "# inline string"\n# future agent: keep this\n'
            )
            self.assertIn("test.py:2", check(1))

    def test_syntax(self):
        with tempfile.TemporaryDirectory() as folder:
            inputs = {
                "demo.tsx": """import {useEffect as sync} from 'react'
import * as R from 'react'
sync(()=>{}, [])
R.useEffect(()=>{})
window.setTimeout(()=>{}, 0)
requestIdleCallback(run)
const alias = globalThis.requestAnimationFrame
alias(draw)
const a = 'useEffect() // not a comment'
const b = <div>{/* next agent: change this */}</div>
function x(){ // stale narration
  return 'https://example.com'
}
/** Public API. */
export function okay(){}
const y = 3 // trailing
// @ts-ignore
it.only('bad',()=>{})
debugger;
""",
                "license.ts": """// SPDX-License-Identifier: MIT
/* upstream issue https://example.com/42 */
const x = '/* no */'
const re = /https?:\\/\\//
""",
                "queue.test.ts": "setTimeout(done, 10)",
                "adapter.ts": "React.useEffect(fn)\nsetInterval(fn,100)",
                "old.ts": "useEffect(fn)\nconst y = 2",
                "end.ts": "// todo: rewrite",
                "empty.ts": "// guide\n",
            }
            jobs = []
            for path, body in inputs.items():
                (Path(folder) / path).write_text(body, encoding="utf8")
                jobs.append(
                    dict(
                        path=path,
                        ranges=[[2 if path == "old.ts" else 1, 100]],
                        allow=["effect"] if path == "adapter.ts" else [],
                    )
                )
            result = json.loads(
                subprocess.check_output(
                    ["node", HERE / "lint.cjs"],
                    cwd=folder,
                    input=json.dumps(jobs).encode(),
                )
            )
            actual = sorted((i["path"], i["line"], i["rule"]) for i in result)
            want = [
                ("demo.tsx", line, rule)
                for line, rule in [
                    (3, "effect"),
                    (4, "effect"),
                    (5, "timer"),
                    (6, "timer"),
                    (8, "timer"),
                    (10, "handoff"),
                    (11, "comment"),
                    (16, "comment"),
                    (17, "suppression"),
                    (18, "restricted-test"),
                    (19, "debug"),
                ]
            ]
            self.assertEqual(
                actual,
                sorted(
                    want
                    + [
                        ("adapter.ts", 2, "timer"),
                        ("end.ts", 1, "handoff"),
                        ("empty.ts", 1, "comment"),
                    ]
                ),
            )


if __name__ == "__main__":
    unittest.main()
