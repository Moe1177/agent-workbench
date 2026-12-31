import json
import os
import tempfile
import unittest
from pathlib import Path

from lab.architecture import analyze


class Architecture(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(d.name)

    def check(self, files, changed, allow=None):
        for name, code in files.items():
            p = Path(name)
            p.parent.mkdir(exist_ok=True, parents=True)
            p.write_text(code, encoding="utf8")
        return "\n".join(analyze(files, changed, allow or {}))

    def test_graph(self):
        code = "return Array.from(items).filter(x => x.enabled && x.count > 0).map(x => x.price * x.count).reduce((total, value) => total + value, 0);"
        files = {
            "tsconfig.json": json.dumps(
                {"compilerOptions": {"paths": {"@/*": ["./src/*"]}}}
            ),
            "src/domain/a.ts": "import type {Foo} from '../views/types'\nimport {x} from '@/shared'\nfetch('/data')\nexport function foo(items){"
            + code
            + "}",
            "src/shared.ts": "export * from './infra/client'",
            "src/infra/client.ts": "import '../domain/a'; export const x = 1",
            "src/views/types.ts": "export type Foo = number",
            "src/other.ts": "function bar(items){ " + code + " }",
        }
        p = "src/domain/a.ts"
        result = self.check(files, {p: [[2, 5]]})
        for kind in ["cycle", "boundary", "side-effect", "duplicate"]:
            self.assertIn(kind, result)
        self.assertNotIn("types.ts", result)
        self.assertEqual(self.check(files, {p: [[1, 1]]}), "")
        self.assertEqual(
            self.check(files, {p: [[3, 3]]}, {p: {"side-effect": "Reviewed wrapper"}}),
            "",
        )

    def test_python(self):
        p = "domain/model.py"
        files = {
            p: 'from adapters import repo\nimport requests\nopen("x")',
            "adapters/repo.py": "import domain.model",
        }
        result = self.check(files, {p: [[1, 3]]})
        for k in ("cycle", "integration", "side-effect", "boundary"):
            self.assertIn(k, result)

    def test_route_segment_is_not_a_layer(self):
        path = "src/app/api/(group)/application/[id]/route.ts"
        self.assertEqual(
            self.check({path: "import db from 'mongoose'"}, {path: [[1, 1]]}), ""
        )

    def test_config(self):
        p = "logic/a.js"
        files = {
            p: "import 'custom-client'; require('../ui/b')",
            "ui/b.js": "export const z=1",
            ".agent-architecture.json": json.dumps(
                {"layers": {"domain": ["logic"]}, "clients": ["custom-client"]}
            ),
        }
        result = self.check(files, {p: [[1, 1]]})
        self.assertIn("integration", result)
        self.assertIn("boundary", result)


if __name__ == "__main__":
    unittest.main()
