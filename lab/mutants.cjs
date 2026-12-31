const ts = require("typescript"),
  fs = require("node:fs");
function mutate(file, code) {
  const src = ts.createSourceFile(file, code, ts.ScriptTarget.Latest, true);
  const replacements = {
    "===": "!==",
    "!==": "===",
    "<": "<=",
    ">": ">=",
    "<=": "<",
    ">=": ">",
    "&&": "||",
    "||": "&&",
    "+": "-",
    "-": "+",
    "*": "/",
    "/": "*",
  };
  const out = [];
  function change(node, after) {
    const start = node.getStart(src),
      end = node.end,
      before = code.slice(start, end);
    if (before !== after)
      out.push({
        line: src.getLineAndCharacterOfPosition(start).line + 1,
        before,
        after,
        code: code.slice(0, start) + after + code.slice(end),
      });
  }
  function visit(n) {
    if (ts.isBinaryExpression(n)) {
      const op = n.operatorToken,
        s = op.getText(src);
      if (Object.hasOwn(replacements, s)) change(op, replacements[s]);
    }
    if (ts.isIfStatement(n)) change(n.expression, "false");
    if (ts.isCallExpression(n) && ts.isPropertyAccessExpression(n.expression)) {
      const prop = n.expression.name.text;
      if (
        ["trim", "toLowerCase", "toUpperCase", "sort", "normalize"].includes(
          prop,
        )
      )
        change(n, n.expression.expression.getText(src));
      if (prop === "ceil") change(n.expression.name, "floor");
      if (prop === "shift") change(n.expression.name, "pop");
    }
    if (
      ts.isNumericLiteral(n) &&
      ts.isBinaryExpression(n.parent) &&
      ["0", "1", "60"].includes(n.text)
    )
      change(n, String(+n.text + 1));
    if (ts.isStringLiteral(n) && n.text && ts.isReturnStatement(n.parent))
      change(n, "''");
    ts.forEachChild(n, visit);
  }
  visit(src);
  return out;
}
module.exports = mutate;
if (require.main === module)
  process.stdout.write(
    JSON.stringify(
      mutate(process.argv[2], fs.readFileSync(process.argv[2], "utf8")),
    ),
  );
