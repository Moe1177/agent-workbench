const ts = require("typescript");
const fs = require("node:fs");
const input = JSON.parse(fs.readFileSync(0, "utf8"));
const timers = new Set([
  "setTimeout",
  "setInterval",
  "requestAnimationFrame",
  "requestIdleCallback",
]);

const issues = [];
for (const { path, ranges, allow = [] } of input) {
  const code = fs.readFileSync(path, "utf8");
  const src = ts.createSourceFile(path, code, ts.ScriptTarget.Latest, true);
  const line = (p) => src.getLineAndCharacterOfPosition(p).line + 1;
  function report(rule, start, end, message) {
    const first = line(start),
      last = line(Math.max(start, end - 1));
    if (
      !allow.includes(rule) &&
      ranges.some(([a, b]) => a <= last && b >= first)
    )
      issues.push({ path, line: first, rule, message });
  }
  for (const diag of src.parseDiagnostics)
    report(
      "syntax",
      diag.start,
      diag.start + diag.length,
      ts.flattenDiagnosticMessageText(diag.messageText, " "),
    );
  const comments = new Set();
  function comment(start, end) {
    if (comments.has(start)) return;
    comments.add(start);
    const raw = code.slice(start, end);
    if (
      /@license\b|SPDX-License-Identifier:|^\/\*!|^\/\/\/\s*<reference\b|^\/\*[#@]__PURE__\*\/$/.test(
        raw,
      )
    )
      return;
    if (
      /@ts-(ignore|nocheck|expect-error)|eslint-disable|istanbul ignore|v8 ignore|c8 ignore/.test(
        raw,
      )
    ) {
      report(
        "suppression",
        start,
        end,
        "Keep the check active or narrow and review the exception.",
      );
      return;
    }
    if (
      /\b(next agent|future agent|AI agent|codex|claude|chatgpt|do not remove|never change|TODO|FIXME)\b/i.test(
        raw,
      )
    ) {
      report(
        "handoff",
        start,
        end,
        "Put the constraint in a test or project decision.",
      );
      return;
    }
    if (
      /^\/\*\*[\s\S]*?\*\/$/.test(raw) &&
      /^\s*export\b/.test(code.slice(end))
    )
      return;
    if (
      /https?:\/\/\S+/.test(raw) &&
      /\b(upstream|workaround|bug|issue|spec|RFC)\b/i.test(raw)
    )
      return;
    report(
      "comment",
      start,
      end,
      "Remove narration. Express intent through names and tests or document an external constraint.",
    );
  }
  const kinds = new Map([...timers].map((k) => [k, "timer"]));
  kinds.set("useEffect", "effect");
  const spaces = new Set(["window", "globalThis", "self", "global", "React"]);
  function collect(n) {
    if (ts.isImportDeclaration(n)) {
      const mod = n.moduleSpecifier.text,
        cl = n.importClause,
        b = cl?.namedBindings;
      if (
        [
          "react",
          "timers",
          "node:timers",
          "node:timers/promises",
          "timers/promises",
        ].includes(mod)
      ) {
        if (cl?.name) spaces.add(cl.name.text);
        if (b && ts.isNamespaceImport(b)) spaces.add(b.name.text);
        if (b && ts.isNamedImports(b))
          for (const spec of b.elements) {
            const name = (spec.propertyName || spec.name).text;
            if (kinds.has(name)) kinds.set(spec.name.text, kinds.get(name));
          }
      }
    }
    if (ts.isVariableDeclaration(n) && n.initializer) {
      if (ts.isIdentifier(n.name)) {
        const rule = classify(n.initializer);
        if (rule) kinds.set(n.name.text, rule);
      } else if (
        ts.isObjectBindingPattern(n.name) &&
        spaces.has(n.initializer.getText(src))
      ) {
        for (const b of n.name.elements) {
          const rule = kinds.get((b.propertyName || b.name).text);
          if (rule) kinds.set(b.name.text, rule);
        }
      }
    }
    ts.forEachChild(n, collect);
  }
  function classify(n) {
    while (ts.isParenthesizedExpression(n) || ts.isNonNullExpression(n))
      n = n.expression;
    if (ts.isIdentifier(n)) return kinds.get(n.text);
    if (
      (ts.isPropertyAccessExpression(n) || ts.isElementAccessExpression(n)) &&
      spaces.has(n.expression.getText(src))
    ) {
      const p = n.name || n.argumentExpression;
      if (n.name || ts.isStringLiteral(p)) return kinds.get(p.text);
    }
  }
  const test =
    /(^|\/)(__tests__|tests?|e2e)\//.test(path) ||
    /\.(spec|test)\.[^.]+$/.test(path);
  function visit(n) {
    ts.forEachLeadingCommentRange(code, n.pos, comment);
    ts.forEachTrailingCommentRange(code, n.end, comment);
    if (ts.isCallExpression(n)) {
      const callee = n.expression,
        rule = classify(callee);
      if (rule === "effect")
        report(
          rule,
          callee.getStart(src),
          callee.end,
          "Derive state during render or handle the event directly. Isolate external synchronization in a reviewed adapter.",
        );
      if (rule === "timer" && !test)
        report(
          rule,
          callee.getStart(src),
          callee.end,
          "Wait for a real event or use a reviewed scheduling adapter with cleanup.",
        );
      if (/^(it|test|describe)\.(only|skip)$/.test(callee.getText(src)))
        report(
          "restricted-test",
          callee.getStart(src),
          callee.end,
          "Restore test coverage.",
        );
    }
    if (ts.isDebuggerStatement(n))
      report("debug", n.getStart(src), n.end, "Remove debugger.");
    for (const child of n.getChildren(src))
      if (!ts.isJSDoc(child)) visit(child);
  }
  collect(src);
  visit(src);
}
console.log(JSON.stringify(issues));
