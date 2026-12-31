"""Review changed dependency edges and function bodies in the current Git snapshot."""

import ast
import hashlib
import json
import re
import subprocess
from collections import defaultdict, deque
from pathlib import Path

JS = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts"}
SKIP = {
    ".next",
    ".venv",
    "venv",
    "node_modules",
    "vendor",
    "dist",
    "generated",
    "coverage",
    "build",
    "__pycache__",
}
LAYERS = {
    "domain": ["domain", "core", "entities"],
    "ui": ["ui", "components", "views", "pages"],
    "application": ["application", "usecases", "use-cases"],
    "adapter": [
        "adapters",
        "infra",
        "infrastructure",
        "integrations",
        "repositories",
        "data",
        "api",
        "gateway",
    ],
}
DENIED = {
    "domain": ["ui", "application", "adapter"],
    "application": ["ui", "adapter"],
    "ui": ["adapter"],
    "adapter": ["ui"],
}
CLIENTS = {
    "axios",
    "node:fs",
    "node:fs/promises",
    "fs",
    "fs/promises",
    "node:http",
    "node:https",
    "http",
    "https",
    "mongodb",
    "mongoose",
    "pg",
    "redis",
    "@prisma/client",
    "@supabase/supabase-js",
    "requests",
    "httpx",
    "boto3",
    "sqlite3",
    "psycopg",
}


def python_graph(file, known):
    data = {"imports": [], "calls": [], "bodies": []}
    try:
        tree = ast.parse(Path(file).read_bytes())
    except SyntaxError:
        return data
    for n in ast.walk(tree):
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            parent = Path(file).parent
            if isinstance(n, ast.ImportFrom):
                names = [(n.module or "") + "." + a.name for a in n.names]
                if n.module:
                    names.append(n.module)
                roots = (
                    [
                        parent.parents[n.level - 2]
                        if n.level > 1 and n.level <= len(parent.parents) + 1
                        else parent
                    ]
                    if n.level
                    else [Path("."), Path("src")]
                )
            else:
                names = [a.name for a in n.names]
                roots = [Path("."), Path("src")]
            for name in names:
                mod = name.strip(".").replace(".", "/")
                target = next(
                    (
                        p
                        for r in roots
                        for s in (mod + ".py", mod + "/__init__.py")
                        if (p := (r / s).as_posix()) in known
                    ),
                    None,
                )
                data["imports"].append(
                    (name.split(".")[0], target, n.lineno, n.end_lineno)
                )
        if isinstance(n, ast.Call) and ast.unparse(n.func) in (
            "open",
            "requests.get",
            "requests.post",
            "httpx.get",
            "httpx.post",
            "urllib.request.urlopen",
            "subprocess.run",
        ):
            data["calls"].append((ast.unparse(n.func), n.lineno, n.lineno))
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            body = n.body
            if ast.get_docstring(n) is not None:
                body = body[1:]
            if body and sum(1 for s in body for _ in ast.walk(s)) >= 32:
                digest = hashlib.sha256(
                    ast.dump(ast.Module(body=body, type_ignores=[])).encode()
                ).hexdigest()
                data["bodies"].append((digest, body[0].lineno, n.end_lineno))
    return data


def analyze(paths, changed, allow):
    config = Path(".agent-architecture.json")
    rules = (
        json.loads(config.read_text(encoding="utf-8-sig")) if config.is_file() else {}
    )
    layers = LAYERS | rules.get("layers", {})
    denied = DENIED | rules.get("forbid", {})
    clients = CLIENTS | set(rules.get("clients", []))

    def layer(p):
        if "api" in layers["adapter"] and re.search(r"(^|/)(app|pages)/api/", p):
            return "adapter"
        for part in reversed(Path(p).parts[:-1]):
            for kind, dirs in layers.items():
                if part.lower() in dirs:
                    return kind
        return None

    graph, edges = dependency_graph(paths, changed)
    selected = set(changed).intersection(graph)
    groups = defaultdict(list)
    for p, node in graph.items():
        for d, a, b in node["bodies"]:
            groups[d].append((p, a, b))
    results = set()

    def report(p, line, rule, msg):
        reason = allow.get(p, {}).get(rule)
        if not isinstance(reason, str) or not reason.strip():
            results.add(f"{p}:{line} {rule}: {msg}")

    for p in sorted(selected):
        kind = layer(p)

        def touched(a, b):
            return any(a <= end and b >= start for start, end in changed[p])

        for spec, t, a, b in graph[p]["imports"]:
            if not touched(a, b):
                continue
            if kind in ("domain", "application", "ui") and spec in clients and not t:
                report(
                    p,
                    a,
                    "integration",
                    f"{spec} belongs in an adapter. Pass the operation into {kind}.",
                )
            if t not in graph:
                continue
            queue = deque([t])
            parents = {t: None}
            found = set()
            while queue:
                cur = queue.popleft()
                dest = layer(cur)
                if cur == p or dest in denied.get(kind, []) and dest not in found:
                    chain = []
                    cursor = cur
                    while cursor is not None:
                        chain.append(cursor)
                        cursor = parents[cursor]
                    trail = " -> ".join([p, *reversed(chain)])
                    if cur == p:
                        report(p, a, "cycle", trail)
                    else:
                        report(p, a, "boundary", trail)
                    found.add(dest)
                for dep in sorted(edges[cur]):
                    if dep not in parents:
                        parents[dep] = cur
                        queue.append(dep)
        if kind in ("domain", "application", "ui"):
            for name, a, b in graph[p]["calls"]:
                if touched(a, b):
                    report(
                        p,
                        a,
                        "side-effect",
                        f"Move {name} behind an adapter or inject an operation.",
                    )
        for digest, a, b in graph[p]["bodies"]:
            if touched(a, b):
                other = next(
                    (x for x in sorted(groups[digest]) if x[:2] != (p, a)), None
                )
                if other:
                    report(
                        p,
                        a,
                        "duplicate",
                        f"Matching function body at {other[0]}:{other[1]}. Review shared ownership.",
                    )
    return sorted(results)


def dependency_graph(paths, changed):
    def relevant(p):
        path = Path(p)
        return (
            path.suffix in JS | {".py"}
            and not SKIP.intersection(path.parts)
            and not re.search(
                r"(^|/)(__tests__|tests?|e2e)/|[.](spec|test|d)[.]|(^|/)test_[^/]+\.py$",
                p,
            )
            and path.is_file()
            and not path.is_symlink()
            and path.resolve().is_relative_to(Path.cwd())
        )

    selected = {p for p in changed if relevant(p)}
    if not selected:
        return {}, {}
    known = {p for p in paths if relevant(p)}
    graph = {}
    js = sorted(p for p in known if Path(p).suffix in JS)
    if any(Path(p).suffix in JS for p in selected):
        graph = json.loads(
            subprocess.check_output(
                ["node", Path(__file__).with_name("graph.cjs")],
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                input=json.dumps(js).encode(),
            )
        )
    if any(p.endswith(".py") for p in selected):
        graph.update({p: python_graph(p, known) for p in known if p.endswith(".py")})
    edges = {
        p: {t for _, t, *_ in node["imports"] if t in graph}
        for p, node in graph.items()
    }
    return graph, edges
