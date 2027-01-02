const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { test } = require("node:test");
const vm = require("node:vm");

class Node {
  constructor(tag) {
    Object.assign(this, { tag, attrs: {}, on: {}, children: [], style: {}, dataset: {} });
  }
  append(...items) {
    this.children.push(...items);
  }
  replaceChildren(...items) {
    this.children = items;
  }
  setAttribute(key, value) {
    this.attrs[key] = value;
  }
  addEventListener(name, run) {
    this.on[name] = run;
  }
  querySelectorAll() {
    return [];
  }
  querySelector(tag) {
    return all(this.children, (n) => n.tag === tag)[0];
  }
  click() {
    this.on.click();
  }
  get textContent() {
    return this.children.map((c) => c.textContent ?? String(c)).join(" ");
  }
  set textContent(text) {
    this.children = [text];
  }
}

function page(store) {
  const ids = {};
  const context = vm.createContext({
    Intl,
    addEventListener() {},
    innerWidth: 1280,
    location: { hash: "#now" },
    sessionStorage: { getItem() {} },
    fetch: () => new Promise(() => {}),
    document: {
      createElement: (tag) => new Node(tag),
      createElementNS: (_, tag) => new Node(tag),
      getElementById: (id) => (ids[id] ??= new Node(id)),
    },
  });
  for (const file of ["adapters/server.js", "app.js"])
    vm.runInContext(fs.readFileSync(path.join(__dirname, "ui", file), "utf8"), context);
  context.data = store;
  vm.runInContext("Object.assign(store, data)", context);
  return Object.assign((code) => vm.runInContext(code, context), { ids });
}
const all = (tree, want) =>
  [tree].flat(Infinity).filter((n) => n instanceof Node).flatMap((n) => [
    ...(want(n) ? [n] : []),
    ...all(n.children, want),
  ]);
const rows = (tree) =>
  all(tree, (n) => n.tag === "tbody").flatMap((n) => n.children).map((n) => n.textContent);
function type(run, draw, text) {
  const [box] = all(run(draw), (n) => n.attrs.id?.startsWith("search-"));
  assert.ok(box, `${draw} has no search`);
  box.on.input({ target: { value: text } });
  return run(draw);
}
const thread = (id, title, more) => ({
  id, title, project: "Demo", model: "m", status: "completed", kind: "", parent: null,
  updated: "2026-01-01T10:00:00Z", ...more,
});

test("a search narrows every table of models, checks and reports", () => {
  const check = (project) => ({ project, ok: true, files: 1, lint: 0, architecture: 0, at: 1 });
  const run = page({
    live: { data: [thread("1", "One", { model: "alpha" }), thread("2", "Two", { model: "beta" })] },
    usage: { data: { days: [], runs: [], tokens: [], limits: [], notices: [] } },
    checks: {
      data: {
        quality: [check("alpha"), check("beta")],
        mutations: [["alpha.jsonl", 1, 1, 0, 0, "Checked"], ["beta.jsonl", 1, 1, 0, 0, "Checked"]],
      },
    },
  });
  for (const [draw, count] of [["drawModels()", 1], ["drawChecks()", 2]]) {
    assert.equal(rows(run(draw)).length, 2 * count);
    const left = rows(type(run, draw, " ALPHA "));
    assert.equal(left.length, count);
    assert.ok(left.every((text) => text.includes("alpha")));
  }
});

test("the map search reaches every match and Enter opens the first", () => {
  const live = Array.from({ length: 10 }, (_, i) => thread(`t${i}`, "Review", { model: `m${i}` }));
  live.push(thread("x", "Review"), thread("y", "Fix", { status: "failed" }));
  const run = page({ live: { data: live } });
  const hits = (tree) => all(tree, (n) => n.attrs.id?.startsWith("hit-"));
  const found = hits(type(run, 'drawMap("threads")', "review"));
  assert.equal(found.length, 11);
  assert.equal(new Set(found.map((n) => n.textContent)).size, 11);
  assert.deepEqual(hits(type(run, 'drawMap("threads")', "failed")).map((n) => n.attrs.id), ["hit-y"]);

  const files = page({ graph: { data: { name: "demo", edges: { "src/app.js": [], "app.js": [] } } } });
  const drawn = type(files, 'drawMap("code")', "app.js");
  files.ids.hits = all(drawn, (n) => n.attrs.id === "hits")[0];
  const [box] = all(drawn, (n) => n.attrs.id === "search-find");
  box.on.keydown({ key: "Enter" });
  assert.equal(files("location.hash"), "#map/code/app.js");
});

test("every search matches the shown text and the original value", () => {
  const states = Object.entries(JSON.parse(page({})("JSON.stringify(STATES)")))
    .filter(([status]) => !["alert", "pass"].includes(status));
  const live = states.map(([status], i) => thread(`t${i}`, "Task", { status }));
  const health = live.map((t) => ({ ...t, seconds: 1, wait_pct: 0, quiet_seconds: 1, flags: [] }));
  const report = (name, result) => [name, 1, 1, 0, 0, result];
  const run = page({
    live: { data: live },
    health: { data: health },
    checks: {
      data: {
        quality: [],
        mutations: [
          report("run-1767225600000123456.jsonl", "Checked"),
          report("run-1767229200000123456.jsonl", "Incomplete"),
        ],
      },
    },
  });
  const count = (draw, text) => {
    const tree = type(run, draw, text);
    return draw.startsWith("drawMap")
      ? all(tree, (n) => n.attrs.id?.startsWith("hit-")).length
      : rows(tree).length;
  };
  for (const [scope, draw] of [["all", "drawThreads()"], ["health", "drawThreads()"], ["", 'drawMap("threads")']]) {
    if (scope) run(`ui.scope = "${scope}"`);
    for (const [raw, [label]] of states)
      for (const text of [raw, label]) {
        const found = count(draw, text);
        assert.ok(found > 0 && found < states.length, `${scope || draw} ${text}: ${found}`);
      }
  }
  for (const [text, found] of [["run-1767225600000123456.jsonl", 1], ["run-", 2], ["jsonl", 2], ["checked", 1], ["complete", 2], ["incomplete", 1]])
    assert.equal(count("drawChecks()", text), found, text);
});

test("every search finds a row by any text that row shows", () => {
  const live = [
    thread("a", "Boss", { model: "alpha", status: "running" }),
    thread("b", "Kid", { kind: "subagent", parent: "a", model: null, status: "failed" }),
  ];
  const run = page({
    live: { data: live },
    health: {
      data: [
        { ...live[0], seconds: 300, wait_pct: 50, quiet_seconds: 60, flags: ["long wait"] },
        { ...live[1], seconds: 7200, wait_pct: 25, quiet_seconds: 30, flags: [] },
      ],
    },
    usage: { data: { days: [], runs: [], tokens: [], limits: [], notices: [] } },
    checks: {
      data: {
        quality: [
          { project: "one", ok: true, files: 3, lint: 0, architecture: 0, at: 1 },
          { project: "two", ok: false, files: 4, lint: 5, architecture: 6, at: 90000 },
        ],
        mutations: [["run-1767225600000123456.jsonl", 7, 8, 9, 1, "Checked"]],
      },
    },
  });
  const shown = (tree) => [
    ...all(tree, (n) => n.tag === "tr" && n.children[0].tag === "td"),
    ...all(tree, (n) => n.attrs.id?.startsWith("hit-")),
  ];
  const scopes = ["all", "active", "delegates", "health"].map((s) => [s, "drawThreads()"]);
  for (const [scope, draw] of [...scopes, ["all", "drawModels()"], ["all", "drawChecks()"], ["all", 'drawMap("threads")']]) {
    run(`ui.scope = "${scope}"`);
    const seen = shown(type(run, draw, /Map|Threads/.test(draw) ? "demo" : ""));
    assert.ok(seen.length, draw);
    for (const line of seen)
      for (const cell of line.children) {
        const left = shown(type(run, draw, cell.textContent)).map((n) => n.textContent);
        assert.ok(left.includes(line.textContent), `${scope} ${draw}: ${cell.textContent}`);
      }
    type(run, draw, "");
  }
  run('ui.scope = "delegates"');
  assert.equal(rows(type(run, "drawThreads()", "delegate of boss")).length, 1);
});

test("a wikilink opens only the note its own file links to", () => {
  const note = (id, links) => ({
    id, file: "rules.md", name: "rules", layer: "topic", kind: "", about: "", text: "See [[rules]].",
    bytes: 1, modified: 1, links, problems: [],
  });
  const run = page({});
  const open = (links) => {
    run("globalThis").every = [
      [note("A/rules.md", []), "A"],
      [note("B/rules.md", []), "B"],
      [{ ...note("B/guide.md", links), file: "guide.md", name: "guide" }, "B"],
    ];
    const pane = run("memoryPane(every[2], every)");
    const [body] = all(pane, (n) => n.attrs.class === "body");
    return all(body, (n) => n.tag === "a").map((n) => n.attrs.href);
  };
  assert.deepEqual(open(["B/rules.md"]), ["#memory/B%2Frules.md"]);
  assert.deepEqual(open([]), []);
});
