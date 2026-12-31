const fs = require("node:fs");
const path = require("node:path");
const ts = require("typescript");
const { createHash } = require("node:crypto");
const files = JSON.parse(fs.readFileSync(0, "utf8"));
const known = new Set(files);
const relative = (p) =>
  path.relative(process.cwd(), p).split(path.sep).join("/");
const configs = new Map();
const host = {
  ...ts.sys,
  directoryExists: (dir) =>
    !dir.split(/[\\/]/).includes("node_modules") && ts.sys.directoryExists(dir),
  fileExists: (name) =>
    known.has(relative(name)) ||
    (path.basename(name) === "package.json" && ts.sys.fileExists(name)),
};
function options(file) {
  const find = (name) =>
    ts.findConfigFile(
      path.dirname(path.resolve(file)),
      ts.sys.fileExists,
      name,
    );
  const cfg = find("tsconfig.json") || find("jsconfig.json");
  if (!cfg || relative(cfg).startsWith("..")) return {};
  if (!configs.has(cfg)) {
    const parsed = ts.getParsedCommandLineOfConfigFile(
      cfg,
      {},
      {
        ...ts.sys,
        onUnRecoverableConfigFileDiagnostic: () => {},
      },
    );
    configs.set(cfg, parsed?.options || {});
  }
  return configs.get(cfg);
}
function analyze(file) {
  const src = ts.createSourceFile(
    file,
    fs.readFileSync(file, "utf8"),
    ts.ScriptTarget.Latest,
    true,
  );
  const imports = [],
    calls = [],
    bodies = [];
  const line = (p) => src.getLineAndCharacterOfPosition(p).line + 1;
  const loc = (n) => [line(n.getStart(src)), line(n.end - 1)];
  const opts = options(file);
  function link(node, name) {
    if (!name || !ts.isStringLiteralLike(name)) return;
    const spec = name.text;
    const resolved = ts.resolveModuleName(
      spec,
      path.resolve(file),
      {
        moduleResolution: ts.ModuleResolutionKind.Node10,
        allowJs: true,
        ...opts,
      },
      host,
    ).resolvedModule;
    const target = resolved && relative(resolved.resolvedFileName);
    imports.push([spec, known.has(target) ? target : null, ...loc(node)]);
  }
  function visit(n) {
    if (ts.isImportDeclaration(n)) {
      const c = n.importClause,
        b = c?.namedBindings;
      const justTypes =
        b &&
        ts.isNamedImports(b) &&
        !c.name &&
        b.elements.length &&
        b.elements.every((e) => e.isTypeOnly);
      if (!c?.isTypeOnly && !justTypes) link(n, n.moduleSpecifier);
    }
    if (ts.isExportDeclaration(n) && !n.isTypeOnly) {
      const b = n.exportClause;
      if (
        !(
          b &&
          ts.isNamedExports(b) &&
          b.elements.length &&
          b.elements.every((e) => e.isTypeOnly)
        )
      )
        link(n, n.moduleSpecifier);
    }
    if (ts.isCallExpression(n) || ts.isNewExpression(n)) {
      const name = n.expression.getText(src);
      if (name === "require" || name === "import") link(n, n.arguments?.[0]);
      else if (
        /^(?:(?:globalThis|window)\.)?(?:fetch|WebSocket|XMLHttpRequest|EventSource|localStorage\.\w+|sessionStorage\.\w+|indexedDB\.open|navigator\.sendBeacon|axios(?:\.\w+)?)$/.test(
          name,
        )
      )
        calls.push([name, ...loc(n.expression)]);
    }
    if (ts.isFunctionLike(n) && n.body && ts.isBlock(n.body)) {
      const tokens = [];
      function collect(t) {
        if (ts.isJSDoc(t)) return;
        if (ts.isToken(t))
          tokens.push(
            ts.isStringLiteral(t) ? JSON.stringify(t.text) : t.getText(src),
          );
        else t.getChildren(src).forEach(collect);
      }
      collect(n.body);
      if (tokens.length >= 42)
        bodies.push([
          createHash("sha256").update(JSON.stringify(tokens)).digest("hex"),
          ...loc(n.body),
        ]);
    }
    ts.forEachChild(n, visit);
  }
  visit(src);
  return { imports, calls, bodies };
}
process.stdout.write(
  JSON.stringify(Object.fromEntries(files.map((f) => [f, analyze(f)]))),
);
