const SVG = "http://www.w3.org/2000/svg";
const DAY = 86400;
const LIVE = ["running", "starting", "preparing", "queued", "waiting"];
const STATES = {
  running: ["Running", "run", "M5 3l8 5-8 5z"],
  starting: ["Starting", "run", "M5 3l8 5-8 5z"],
  preparing: ["Starting", "run", "M5 3l8 5-8 5z"],
  queued: ["Queued", "run", "M8 4v4l3 2M8 2a6 6 0 100 12A6 6 0 008 2"],
  waiting: ["Waiting for you", "wait", "M5 3v10M11 3v10"],
  completed: ["Finished", "", "M3 8l4 4 6-8"],
  failed: ["Failed", "bad", "M4 4l8 8M12 4l-8 8"],
  cancelled: ["Cancelled", "", "M4 8h8"],
  interrupted: ["Interrupted", "", "M4 8h8"],
  rolled_back: ["Rolled back", "", "M6 4L3 7l3 3M3 7h7a3 3 0 010 6"],
  idle: ["Not started", "", "M8 5a3 3 0 100 6 3 3 0 000-6"],
  alert: ["Check", "wait", "M8 2l6 11H2zM8 6v3"],
  pass: ["Pass", "good", "M3 8l4 4 6-8"],
};
const KINDS = {
  feedback: ["How you like to work", "blue"],
  project: ["Project facts", "brick"],
  reference: ["Where to look", "teal"],
  user: ["About you", "plum"],
  other: ["No type given", "plain"],
};
const PROBLEMS = {
  stale: "Source changed, check it",
  unlisted: "Missing from the catalog",
  dead: "Catalog points at nothing",
  broken: "Broken link",
  differs: "Instruction files differ",
  missing: "File missing",
  unreadable: "Cannot be read",
};
const LAYERS = {
  always: "Loaded in every session",
  project: "Loaded when the project opens",
  catalog: "Loaded when the project opens, by Claude",
  topic: "Opened by Claude when the catalog line is relevant",
  decision: "Looked up by topic name, by Claude and Codex",
  docs: "Read only when asked",
};
const VIEWS = {
  now: ["Now", drawNow, { health: 3, checks: 12 }],
  threads: ["Threads", drawThreads, { health: 3 }],
  memory: ["Memory", drawMemory, { memory: 12 }],
  usage: ["Usage", drawUsage, { usage: 12 }],
  models: ["Models", drawModels, { usage: 12 }],
  checks: ["Checks", drawChecks, { checks: 12 }],
  map: ["Map", drawMap, { projects: 60 }],
};
const PATHS = { usage: () => `usage?days=${ui.days}` };

const store = {};
const ui = {
  days: 30,
  model: "",
  measure: "fresh",
  trend: "rate",
  scope: "all",
  query: "",
  find: "",
  name: "",
  check: "",
  root: "",
  drafts: {},
  open: new Set(),
  sending: false,
};
const byId = (id) => document.getElementById(id);

function fill(node, props, children) {
  for (const [key, value] of Object.entries(props)) {
    if (value == null || value === false) continue;
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key === "value") node.value = value;
    else if (key === "width") node.style.width = value;
    else node.setAttribute(key, value === true ? "" : value);
  }
  node.append(...children.flat(Infinity).filter((c) => c != null && c !== false));
  return node;
}
const h = (tag, props, ...children) =>
  fill(document.createElement(tag), props || {}, children);
const s = (tag, { width, ...props }, ...children) => {
  const node = fill(document.createElementNS(SVG, tag), props, children);
  if (width != null) node.setAttribute("width", width);
  return node;
};
const icon = (path) =>
  s("svg", { class: "icon", viewBox: "0 0 16 16", "aria-hidden": "true" },
    s("path", { d: path }));

function state(name, text) {
  const [label, tone, path] = STATES[name] || [name, "", STATES.idle[2]];
  return h("span", { class: `state ${tone}` }, icon(path), text ?? label);
}
const plural = (n, word, many = `${word}s`) =>
  `${n.toLocaleString("en")} ${n === 1 ? word : many}`;
const compact = (n) =>
  new Intl.NumberFormat("en", {
    notation: "compact",
    maximumSignificantDigits: 3,
  }).format(n);
const size = (n) =>
  n < 1000 ? plural(n, "byte") : `${(n / 1000).toFixed(1)} kB`;
const total = (files) => files.reduce((sum, file) => sum + file.bytes, 0);
const when = (value) =>
  value
    ? new Date(typeof value === "number" ? value * 1000 : value).toLocaleString(
        "en",
        { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" },
      )
    : "Unknown";
const day = (text) =>
  new Date(`${text}T12:00`).toLocaleDateString("en", {
    month: "short",
    day: "numeric",
  });
function duration(seconds) {
  if (seconds == null) return "None";
  if (seconds < 60) return `${Math.round(seconds)} s`;
  if (seconds < 5400) return `${Math.round(seconds / 60)} min`;
  return `${(seconds / 3600).toFixed(1)} h`;
}
const since = (value) => (Date.now() - new Date(value)) / 1000;
const ago = (value) =>
  since(value) < DAY ? `${duration(since(value))} ago` : when(value);

async function load(name, path = PATHS[name]?.() || name) {
  const before = store[name] || {};
  if (before.loading === path) return;
  const pending = { ...before, loading: path };
  store[name] = pending;
  if (!before.data) render();
  let result;
  try {
    result = { data: await api(path) };
  } catch (error) {
    result = { error: error.message };
  }
  if (store[name] !== pending) return;
  store[name] = result;
  if (
    JSON.stringify([before.data, before.error]) !==
    JSON.stringify([result.data, result.error])
  )
    refresh();
}

async function listen() {
  try {
    for await (const beat of beats()) {
      if (ui.late) refresh();
      load("live");
      for (const [name, every] of Object.entries(VIEWS[route()[0]][2]))
        if (beat % every === 0) load(name);
    }
  } catch {}
  byId("pulse").className = "bad";
  byId("pulse").textContent =
    "Stopped. Close this window and run dashboard.py again.";
}

function route() {
  const [view, ...rest] = location.hash.slice(1).split("/");
  return [VIEWS[view] ? view : "now", ...rest.map(decodeURIComponent)];
}
const link = (...parts) => `#${parts.map(encodeURIComponent).join("/")}`;
const go = (...parts) => {
  location.hash = link(...parts);
};

function refresh() {
  const selection = getSelection();
  if (!selection.isCollapsed && byId("main").contains(selection.focusNode))
    ui.late = true;
  else render();
}

function render() {
  ui.late = false;
  const active = document.activeElement;
  const caret = active?.matches("input:not([type]), textarea")
    ? [active.selectionStart, active.selectionEnd]
    : null;
  const main = byId("main");
  const kept = [...main.querySelectorAll("[data-keep]")].map((node) => [
    node.dataset.keep,
    node.scrollTop,
    node.scrollLeft,
  ]);
  const [view, ...rest] = route();
  const top = main.dataset.view === view ? main.scrollTop : 0;
  main.dataset.view = view;
  main.replaceChildren(h("div", { class: "view" }, VIEWS[view][1](...rest)));
  main.scrollTop = top;
  for (const [key, y, x] of kept) {
    const node = main.querySelector(`[data-keep="${CSS.escape(key)}"]`);
    if (node) Object.assign(node, { scrollTop: y, scrollLeft: x });
  }
  if (active?.id && !active.isConnected) {
    const again = byId(active.id);
    again?.focus({ preventScroll: true });
    if (caret) again?.setSelectionRange(...caret);
  }
  drawLinks(view);
}

function drawLinks(current) {
  const live = store.live || {};
  const running = (live.data || []).filter((t) => LIVE.includes(t.status));
  const links = Object.entries(VIEWS).map(([key, [label]]) =>
    h("a", { href: `#${key}`, "aria-current": key === current && "page" },
      label,
      key === "threads" && running.length > 0 &&
        h("span", { title: "Active threads" }, running.length)));
  const focused = [...byId("links").children].indexOf(document.activeElement);
  byId("links").replaceChildren(...links);
  links[focused]?.focus();
  if (byId("pulse").className !== "bad")
    byId("pulse").textContent = live.error
      ? "T3 data unavailable"
      : live.data ? "Live, from local data" : "Connecting";
}

const head = (title, text) =>
  h("header", null, h("h2", null, title), text && h("p", null, text));
const notice = (text, error) =>
  h("p", { class: `notice ${error ? "error" : ""}`, role: error && "alert" },
    icon(STATES.alert[2]), text);
const empty = (text) => h("p", { class: "empty" }, text);

function waitFor(...names) {
  const failed = names.map((n) => store[n]?.error).find(Boolean);
  if (failed)
    return [
      notice(failed, true),
      h("div", { class: "actions" },
        h("button", { id: "retry", onclick: () => names.forEach((n) => load(n)) },
          "Try again")),
    ];
  return names.every((n) => store[n]?.data) ? null : [empty("Loading…")];
}
function table(columns, rows, name) {
  return h("div", { class: "scroll", "data-keep": name },
    h("table", null,
      h("thead", null, h("tr", null, columns.map(([label, kind]) =>
        h("th", { scope: "col", class: kind }, label)))),
      h("tbody", null, rows.map((row) =>
        h("tr", null, row.map((cell, i) =>
          h("td", { class: columns[i][1] }, cell)))))));
}
function choice(label, key, options, after = render) {
  return h("label", null, label,
    h("select", {
      id: `pick-${key}`,
      onchange: (event) => {
        ui[key] = event.target.value;
        after();
      },
    }, options.map(([value, text]) =>
      h("option", { value, selected: String(ui[key]) === String(value) }, text))));
}
const disclose = (key, summary, ...children) =>
  h("details", {
    open: ui.open.has(key),
    ontoggle: (event) =>
      ui.open[event.target.open ? "add" : "delete"](key),
  }, h("summary", { id: `more-${key}` }, summary), ...children);

const nameOf = (thread) => thread?.title || "Untitled";
const parentOf = (thread) =>
  store.live.data.find((t) => t.id === thread.parent);
function threadRow(thread, right, glyph = thread.status) {
  const parent = thread.kind === "subagent" && parentOf(thread);
  return h("li", null,
    h("button", {
      class: "row",
      id: `row-${thread.id}`,
      onclick: () => go("threads", thread.id),
    },
      state(glyph, ""),
      h("b", null, nameOf(thread)),
      h("span", { class: "muted" }, right),
      h("small", null,
        parent ? `Delegate of ${nameOf(parent)}` : thread.project,
        ", ", thread.model || "unknown model")));
}
const list = (rows, none) =>
  rows.length ? h("ul", { class: "rows" }, rows) : empty(none);

function drawNow() {
  const blocked = waitFor("live");
  if (blocked) return [head("What is happening now"), blocked];
  const threads = store.live.data;
  const signals = (store.health?.data || []).filter((r) => r.flags.length);
  const find = (id) => threads.find((t) => t.id === id);
  const signal = (r) => find(r.id) &&
    threadRow(find(r.id), r.flags.join(", "), "alert");
  const running = threads.filter(
    (t) => LIVE.includes(t.status) && t.status !== "waiting",
  );
  const needs = [
    ...threads.filter((t) => t.status === "waiting")
      .map((t) => threadRow(t, `since ${ago(t.started)}`)),
    ...signals.filter((r) => LIVE.includes(r.status)).map(signal),
  ].filter(Boolean);
  const checks = (store.checks?.data?.quality || [])
    .filter((c, i, all) => all.findIndex((o) => o.project === c.project) === i)
    .filter((c) => !c.ok && since(c.at * 1000) < DAY);
  const wrong = [
    ...threads.filter((t) => t.status === "failed" && since(t.updated) < 7 * DAY)
      .map((t) => threadRow(t, ago(t.updated))),
    ...signals.filter((r) => !LIVE.includes(r.status)).map(signal),
    checks.length > 0 && h("li", null,
      h("button", { class: "row", id: "row-checks", onclick: () => go("checks") },
        state("alert", ""),
        h("b", null, `Code checks to review in ${plural(checks.length, "project")}`),
        h("span", { class: "muted" }, ago(checks[0].at * 1000)),
        h("small", null, checks.slice(0, 3).map((c) => c.project).join(", "),
          checks.length > 3 && ` and ${checks.length - 3} more`))),
  ].filter(Boolean);
  const done = threads
    .filter((t) => t.status === "completed" && t.kind !== "subagent")
    .slice(0, 6);
  const section = (title, rows, none) =>
    h("section", { class: "sheet" }, h("h3", null, title), list(rows, none));
  return [
    head([
      running.length ? `${running.length} running` : "Nothing is running",
      needs.length ? `${needs.length} to look at` : "nothing needs you",
      wrong.length ? `${wrong.length} went wrong` : "nothing went wrong",
    ].join(", ")),
    ["health", "checks"].map((name) =>
      store[name]?.error && notice(store[name].error, true)),
    h("div", { class: "now" },
      h("div", null,
        section("Running",
          running.map((t) => threadRow(t, `for ${duration(since(t.started))}`)),
          "No agent is working. Start a thread in T3 and it shows up here."),
        section("Recently finished",
          done.map((t) => threadRow(t, ago(t.updated))), "No finished threads yet.")),
      h("div", null,
        section("Needs you", needs,
          "No thread is waiting for an answer, and no run looks stuck."),
        section("Went wrong", wrong,
          "No failed thread this week, and no failed code check today."))),
  ];
}

const SCOPES = {
  all: ["All", () => true],
  active: ["Active", (t) => LIVE.includes(t.status)],
  delegates: ["Delegates", (t) => t.kind === "subagent"],
  health: ["Run health", () => false],
};
function drawThreads(chosen) {
  const title = head("Threads",
    "Choose a thread to see its delegates, send it an instruction or ask it to stop.");
  const blocked = waitFor("live");
  if (blocked) return [title, blocked];
  const threads = store.live.data;
  const nested = ui.scope === "all" && !ui.query.trim();
  const children = Map.groupBy(
    threads.filter((t) => t.kind === "subagent"), (t) => t.parent);
  const ids = new Set(threads.map((t) => t.id));

  function row(thread, child) {
    const kids = (nested && !child && children.get(thread.id)) || [];
    const open = ui.open.has(thread.id);
    const busy = kids.filter((t) => LIVE.includes(t.status)).length;
    const line = h("tr", { class: thread.id === chosen && "chosen" },
      h("td", null,
        h("div", { class: `title ${child ? "child" : ""}` },
          !child && nested && (kids.length
            ? h("button", {
                class: "fold",
                id: `fold-${thread.id}`,
                "aria-expanded": String(open),
                "aria-label": `Delegates of ${nameOf(thread)}`,
                onclick: () => {
                  ui.open[open ? "delete" : "add"](thread.id);
                  render();
                },
              }, icon("M6 4l4 4-4 4"))
            : h("span", { class: "spacer" })),
          h("div", null,
            h("button", {
              class: "link",
              id: `open-${thread.id}`,
              onclick: () => go("threads", thread.id),
            }, nameOf(thread)),
            h("div", null, h("small", null, [
              !nested && thread.kind === "subagent" && parentOf(thread) &&
                `Delegate of ${nameOf(parentOf(thread))}`,
              !child && thread.project,
              thread.model || "Unknown model",
              kids.length > 0 && plural(kids.length, "delegate"),
              busy > 0 && `${busy} active`,
            ].filter(Boolean).join(", ")))))),
      h("td", { class: "fixed" }, state(thread.status)),
      h("td", { class: "fixed" }, ago(thread.updated)));
    return [line, open ? kids.map((kid) => row(kid, true)) : []];
  }

  let body;
  if (ui.scope === "health") {
    const rows = store.health?.data || [];
    body = [
      h("p", { class: "muted" },
        "Live runs, plus flagged runs from the last 30 days. Quiet time means nothing was recorded. These are timing hints, so look at the thread in T3 before you act."),
      waitFor("health") || (rows.length
        ? filtered("query", [["Thread"], ["State"], ["Ran for", "number"], ["Waiting", "number"],
            ["Quiet", "number"], ["Signal"]],
          rows.map((r) => [
            h("button", { class: "link", id: `open-${r.id}`, onclick: () => go("threads", r.id) },
              nameOf(r)),
            state(r.status),
            duration(r.seconds),
            `${r.wait_pct}%`,
            duration(r.quiet_seconds),
            r.flags.length ? state("alert", r.flags.join(", ")) : state("pass", "No alert"),
          ]), "health", rows.map((r) => [r.project, r.status]))
        : empty("No live or flagged runs.")),
    ];
  } else {
    const rows = threads.filter((t) => SCOPES[ui.scope][1](t) &&
      !(nested && t.kind === "subagent" && ids.has(t.parent)))
      .map((t) => [t, row(t)])
      .filter(([t, [line]]) => has("query", ...threadWords(t), line.textContent));
    body = rows.length
      ? h("div", { class: "scroll", "data-keep": "threads" },
          h("table", null,
            h("thead", null, h("tr", null,
              ["Thread", "State", "Updated"].map((label) =>
                h("th", { scope: "col" }, label)))),
            h("tbody", null, rows.map(([, lines]) => lines))))
      : empty(ui.query
        ? "No thread matches this search. Clear it or choose another group."
        : "No threads here yet.");
  }
  return [
    title,
    h("div", { class: "split" },
      h("div", { class: "sheet" },
        h("div", { class: "bar" },
          h("div", { class: "scopes", role: "group", "aria-label": "Show" },
            Object.entries(SCOPES).map(([key, [label]]) =>
              h("button", {
                id: `scope-${key}`,
                "aria-pressed": String(ui.scope === key),
                onclick: () => {
                  ui.scope = key;
                  render();
                },
              }, label))),
          search("query", "Search title, project, model or state")),
        body),
      threadPane(threads.find((t) => t.id === chosen), children.get(chosen) || [])),
  ];
}
const has = (key, ...words) =>
  words.join(" ").toLowerCase().includes(ui[key].trim().toLowerCase());
const labelFor = (status) => STATES[status]?.[0] || status;
const threadWords = (t) => [nameOf(t), t.project, t.model || "Unknown model",
  labelFor(t.status), t.status, ago(t.updated), when(t.updated)];
function filtered(key, columns, rows, name, raw = []) {
  const left = rows.filter((row, i) =>
    has(key, ...row.map((cell) => cell?.textContent ?? cell), ...(raw[i] || [])));
  return left.length ? table(columns, left, name) : empty("Nothing matches this search.");
}
const search = (key, label, enter) =>
  h("label", { class: "grow" }, label,
    h("input", {
      id: `search-${key}`,
      value: ui[key],
      oninput: (event) => {
        ui[key] = event.target.value;
        render();
      },
      onkeydown: (event) => { if (event.key === "Enter") enter?.(); },
    }));

const paneTop = (title, view) =>
  h("div", { class: "top" },
    h("h3", null, title),
    h("button", { class: "link", id: "pane-close", onclick: () => go(view) }, "Close"));
const facts = (pairs) =>
  h("dl", null, pairs.filter(([, value]) => value != null && value !== false)
    .map(([label, value]) => [h("dt", null, label), h("dd", null, value)]));

function threadPane(thread, kids) {
  if (!thread)
    return h("aside", { class: "sheet pane" },
      h("h3", null, "No thread chosen"),
      empty("Choose one from the list. Its details and the instruction box open here."));
  const parent = parentOf(thread);
  const child = thread.kind === "subagent";
  const live = LIVE.includes(thread.status);
  const reachable = !child || (live && parent && LIVE.includes(parent.status));
  const health = store.health?.data?.find((r) => r.id === thread.id);
  const ready = reachable && !ui.sending;
  const jump = (t) =>
    h("button", { class: "link", id: `jump-${t.id}`, onclick: () => go("threads", t.id) },
      nameOf(t));
  return h("aside", { class: "sheet pane open", "data-keep": "pane", "aria-label": "Thread details" },
    paneTop(nameOf(thread), "threads"),
    facts([
      ["State", state(thread.status)],
      ["Project", thread.project],
      ["Model", thread.model || "Unknown"],
      ["Started", when(thread.started)],
      ["Updated", when(thread.updated)],
      [child ? "Parent" : "Forked from", parent && jump(parent)],
      ["Waiting", health && `${health.wait_pct}% of ${duration(health.seconds)}`],
      ["Signal", health?.flags.length > 0 && state("alert", health.flags.join(", "))],
    ]),
    h("label", { class: "field" }, "Instruction",
      h("textarea", {
        id: "message",
        disabled: !reachable,
        value: ui.drafts[thread.id] || "",
        oninput: (event) => {
          ui.drafts[thread.id] = event.target.value;
        },
      })),
    h("small", null,
      !reachable
        ? "A delegate can only be reached while it and its parent are running."
        : child
          ? `Goes through the parent thread, ${nameOf(parent)}. You confirm the exact text first.`
          : "You confirm the exact text before anything is sent."),
    h("div", { class: "actions" },
      h("button", {
        id: "send", class: "primary", disabled: !ready,
        onclick: () => review(thread, false),
      }, "Send instruction"),
      h("button", {
        id: "stop", disabled: !ready || !live || thread.status === "waiting",
        onclick: () => review(thread, true),
      }, "Ask to stop")),
    kids.length > 0 && disclose("kids", plural(kids.length, "delegate"),
      h("ul", { class: "rows" }, kids.map((t) =>
        threadRow(t, ago(t.updated))))),
    (kids.length > 0 || parent) &&
      h("a", { class: "link", id: "to-map", href: link("map", "threads", thread.id) },
        "See it on the map"));
}

const say = (text) => {
  byId("toast").textContent = text;
};
async function review(thread, stop) {
  let draft;
  const message = ui.drafts[thread.id] || "";
  try {
    draft = await api("review", { id: thread.id, stop, message });
  } catch (error) {
    return say(error.message);
  }
  const verb = stop ? "Ask to stop" : "Send instruction";
  byId("confirm-title").textContent = `${verb}?`;
  byId("confirm-target").textContent =
    `To ${nameOf(draft)}, in ${draft.project}`;
  byId("confirm-message").textContent = draft.message;
  byId("confirm-send").textContent = verb;
  byId("confirm-send").onclick = async () => {
    byId("confirm").close();
    ui.sending = true;
    say("Sending to T3…");
    render();
    try {
      await api("send", { ticket: draft.ticket });
      if (!stop && ui.drafts[thread.id] === message) delete ui.drafts[thread.id];
      say("Sent. Open the thread in T3 to see the reply.");
    } catch (error) {
      say(error.message);
    }
    ui.sending = false;
    render();
    load("live");
  };
  byId("confirm").showModal();
}

const PIXELS_PER_KB = 10;
const spineWidth = (file) =>
  Math.round(Math.min(110, Math.max(20, (file.bytes / 1000) * PIXELS_PER_KB)));
const labelOf = (file) =>
  ["topic", "decision"].includes(file.layer) ? file.name : file.file;
const atStart = (file) => ["project", "catalog"].includes(file.layer);

function spine(file, chosen) {
  const [label, tone] = KINDS[file.kind] || KINDS.other;
  const card = file.layer !== "topic";
  const flagged = file.problems.length > 0;
  const title = [
    card ? labelOf(file) : `${file.name} (${label.toLowerCase()})`,
    size(file.bytes),
    ...file.problems.map((p) => PROBLEMS[p.kind]),
  ].join(", ");
  return h("button", {
    class: `spine ${card ? "card" : tone}`,
    id: `spine-${file.id}`,
    title,
    "aria-label": title,
    "aria-pressed": String(file.id === chosen),
    width: `${spineWidth(file)}px`,
    onclick: () => go("memory", file.id),
  },
    h("span", null, labelOf(file)),
    flagged && h("i", { "aria-hidden": "true" }, "!"));
}
function shelf(files, chosen, name) {
  const middle = new Map();
  let x = 0;
  for (const file of files) {
    middle.set(file.id, x + spineWidth(file) / 2);
    x += spineWidth(file) + 2;
  }
  const arcs = files.flatMap((file) => file.links
    .filter((id) => middle.has(id))
    .map((id) => {
      const [a, b] = [middle.get(file.id), middle.get(id)];
      const rise = Math.min(44, 12 + Math.abs(a - b) / 5);
      const on = chosen === file.id || chosen === id;
      return s("path", { class: on && "on", d: `M${a} 24Q${(a + b) / 2} ${24 - rise} ${b} 24` });
    }));
  return h("div", { class: "shelf", "data-keep": name },
    arcs.length > 0 && s("svg", { class: "arcs", width: x, "aria-hidden": "true" }, arcs),
    files.map((file) => spine(file, chosen)),
    files.flatMap((file) => file.problems.filter((p) => p.kind === "dead"))
      .map((p) => h("div", { class: "spine gap", width: "24px", title: p.text, role: "img", "aria-label": p.text }, "?")));
}

function drawMemory(chosen) {
  const blocked = waitFor("memory");
  if (blocked) return [head("Memory"), blocked];
  const { shared, shelves, docs, notice: note } = store.memory.data;
  const used = shelves.filter((bay) => bay.files.length);
  const bare = shelves.filter((bay) => !bay.files.length);
  const onShelf = used.flatMap((bay) => bay.files.filter((f) => !atStart(f)));
  const every = [
    ...shared.map((file) => [file, "Every project"]),
    ...used.flatMap((bay) => bay.files.map((file) => [file, bay.name])),
    ...docs.map((file) => [file, "Agent Workbench"]),
  ];
  const trouble = every.flatMap(([file, place]) =>
    file.problems.map((p) => ({ ...p, file, place })));
  return [
    head(onShelf.length || shared[0].bytes
      ? `Every session starts with ${size(shared[0].bytes)} of rules. ${plural(onShelf.length, "note stays", "notes stay")} on the shelf until needed.`
      : "No agent memory yet",
      "A small catalog lists what each project knows, so an agent opens only the notes a task calls for. Choose anything below to read it."),
    note && notice(note),
    trouble.length
      ? h("section", { class: "sheet" },
          h("h3", null, plural(trouble.length, "thing to check", "things to check")),
          h("ul", { class: "rows" }, trouble.map((p, i) =>
            h("li", null,
              h("button", { class: "row", id: `trouble-${i}`, onclick: () => go("memory", p.file.id) },
                state("alert", ""),
                h("b", null, `${PROBLEMS[p.kind]}: ${labelOf(p.file)}`),
                h("span", { class: "muted" }, p.place),
                h("small", null, p.text))))))
      : h("p", null, state("pass",
          "No problems. Catalogs, links and sources all line up.")),
    h("div", { class: "split" },
      h("div", { class: "tiers" },
        h("section", { class: "tier" },
          h("h3", null, "Every session loads"),
          h("div", null,
            shelf(shared, chosen, "shared"),
            h("p", null, h("small", null, "CLAUDE.md for Claude and AGENTS.md for Codex ",
              shared.some((f) => f.problems.length) ? "should be identical." : "are identical, as they should be.")))),
        h("section", { class: "tier" },
          h("h3", null, "Opening a project adds its own rules and catalog"),
          used.length > 0 && h("div", { class: "columns" },
            h("span", null, "Loaded when it opens"),
            h("span", null, "On the shelf, opened one at a time. Arcs join linked notes.")),
          used.length
            ? used.map((bay, i) => drawBay(bay, chosen, i))
            : empty("No project has memory yet. A shelf appears when an agent saves its first note."),
          bare.length > 0 && disclose("bare",
            `${plural(bare.length, "project")} with nothing stored`,
            h("p", { class: "muted" }, bare.map((bay) => bay.name).join(", ")))),
        h("section", { class: "tier" },
          h("h3", null, "Workbench documents, read only when asked"),
          docs.length ? shelf(docs, chosen, "docs") : empty("No documents in the workbench folder."))),
      memoryPane(every.find(([file]) => file.id === chosen), every)),
  ];
}
function drawBay(bay, chosen, i) {
  const first = bay.files.filter(atStart);
  const order = (f) =>
    f.layer === "decision" ? 9 : Object.keys(KINDS).indexOf(KINDS[f.kind] ? f.kind : "other");
  const rest = bay.files.filter((f) => !atStart(f))
    .sort((a, b) => order(a) - order(b));
  const counts = `${size(total(first))} at the start, ${size(total(rest))} on the shelf`;
  return h("div", { class: "bay" },
    h("h4", { title: bay.path }, bay.name, h("small", null, counts)),
    shelf(first, chosen, `first${i}`),
    shelf(rest, chosen, `rest${i}`));
}

function prose(text, links) {
  const marks = /(\*\*[^*\n]+\*\*|`[^`\n]+`|\[\[[^\]\n]+\]\]|^#{1,6} .*$)/m;
  return text.split(marks).map((part) => {
    if (/^\*\*.+\*\*$/.test(part)) return h("b", null, part.slice(2, -2));
    if (/^`.+`$/.test(part)) return h("code", null, part.slice(1, -1));
    if (/^#{1,6} /.test(part))
      return h("b", { class: "heading" }, part.replace(/^#+ /, ""));
    const name = part.match(/^\[\[([^\]|#]+).*\]\]$/)?.[1].trim();
    const target = name && links.find((f) => f.name === name || f.file === `${name}.md`);
    return target
      ? h("a", { class: "link", href: link("memory", target.id) }, name)
      : part;
  });
}
function memoryPane(found, every) {
  if (!found)
    return h("aside", { class: "sheet pane" },
      h("h3", null, "How to read the shelves"),
      h("p", null, "Plain cards are rules, catalogs, decisions and documents. Coloured spines are Claude's own notes. Wider means a larger file."),
      h("div", { class: "legend" }, Object.values(KINDS).map(([label, tone]) =>
        h("span", null, h("i", { class: `swatch ${tone}` }), label))),
      facts([
        ["Claude reads", "CLAUDE.md, its catalog, its own notes and workbench decisions"],
        ["Codex reads", "AGENTS.md and workbench decisions"],
      ]),
      h("p", { class: "muted" }, "A decision is tied to one source file. When that file changes, the note is marked for a check. It may still be true."));
  const [file, place] = found;
  const near = every.map(([f]) => f);
  const from = near.filter((f) => f.links.includes(file.id) && f.layer !== "catalog");
  const to = near.filter((f) => file.links.includes(f.id));
  const names = (files) => files.length > 0 && h("ul", null, files.map((f) =>
    h("li", null, h("a", { class: "link", href: link("memory", f.id) }, f.name))));
  const listed = file.layer === "topic" &&
    (file.problems.some((p) => p.kind === "unlisted") ? "Not listed" : "Listed");
  return h("aside", { class: "sheet pane open", "data-keep": "pane", "aria-label": "Memory file" },
    paneTop(labelOf(file), "memory"),
    file.about && file.layer === "topic" && h("p", null, file.about),
    file.problems.map((p) => h("div", null, state("alert", PROBLEMS[p.kind]), h("p", null, p.text))),
    facts([
      ["Belongs to", place],
      ["When", LAYERS[file.layer]],
      ["Type", file.layer === "topic" && (KINDS[file.kind] || KINDS.other)[0]],
      ["Source", file.layer === "decision" && file.about],
      ["Saved", file.saved],
      ["Size", `${size(file.bytes)}, about ${compact(file.bytes / 4)} tokens`],
      ["Changed", when(file.modified)],
      ["Catalog", listed],
      ["Links to", file.layer !== "catalog" && names(to)],
      ["Linked from", names(from)],
    ]),
    h("div", { class: "body" }, prose(file.text.replace(/^---\r?\n[\s\S]*?\r?\n---\s*/, ""), to)));
}

const SERIES = {
  input: ["New input", "blue"],
  output: ["Output", "brick"],
  cache: ["Cached reads", "teal"],
};
const MEASURES = {
  fresh: ["Without cached reads", ["input", "output"]],
  all: ["All tokens", ["cache", "input", "output"]],
  output: ["Output only", ["output"]],
};
const SPANS = [7, 30, 90, 365].map((n) => [n, `Last ${n} days`]);
const spanPicker = () => choice("Period", "days", SPANS, () => load("usage"));
const modelPicker = (rows) => {
  const models = new Set(rows.map((r) => r.model).filter(Boolean));
  if (ui.model) models.add(ui.model);
  return choice("Model", "model",
    [["", "All models"], ...[...models].sort().map((m) => [m, m])]);
};
function usageReady(title) {
  const blocked = waitFor("usage");
  return blocked && [head(title, store.usage?.error ? "" :
    "Reading local session counters. The first read takes a few seconds."), blocked];
}
function niceStep(high) {
  const raw = high / 4 || 1;
  const power = 10 ** Math.floor(Math.log10(raw));
  return [1, 2, 2.5, 5, 10].find((n) => n * power >= raw) * power;
}
function columns(days, stacks, { top, format, tip, label }) {
  const wide = Math.max(320, byId("main").clientWidth - (innerWidth > 820 ? 106 : 74));
  const width = Math.min(wide, 1278);
  const [left, high, base] = [58, 14, 236];
  const most = Math.max(...stacks.map((parts) => parts.reduce((n, p) => n + p[1], 0)));
  const step = top ? top / 4 : niceStep(most);
  const limit = top || step * Math.max(1, Math.ceil(most / step));
  const y = (value) => base - (value / limit) * (base - high);
  const slot = (width - left) / days.length;
  const bar = Math.max(1, Math.min(24, slot * 0.72));
  const bubble = h("div", { class: "tip", hidden: true });
  const show = (i) => {
    bubble.hidden = false;
    bubble.textContent = `${day(days[i])}\n${tip(i)}`;
    const x = ((left + slot * i) / width) * 100;
    bubble.style.left = x > 60 ? "auto" : `calc(${x}% + ${slot + 6}px)`;
    bubble.style.right = x > 60 ? `calc(${100 - x}% + 6px)` : "auto";
  };
  const lines = Array.from({ length: Math.round(limit / step) + 1 }, (_, i) => i * step);
  const every = Math.ceil(days.length / (width / 90));
  return h("div", { class: "chart", onpointerleave: () => { bubble.hidden = true; } },
    s("svg", { viewBox: `0 0 ${width} 262`, role: "img", "aria-label": label },
      lines.map((v) => [
        s("line", { x1: left, x2: width, y1: y(v), y2: y(v) }),
        s("text", { x: left - 8, y: y(v) + 4, "text-anchor": "end" }, format(v)),
      ]),
      stacks.map((parts, i) => {
        const x = left + slot * i + (slot - bar) / 2;
        let sum = 0;
        const shown = parts.filter((p) => p[1] > 0);
        return shown.map(([tone, value], k) => {
          const from = y(sum) - (k ? 2 : 0);
          sum += value;
          const tall = Math.max(1, from - y(sum));
          const r = k === shown.length - 1 ? Math.min(4, bar / 2, tall) : 0;
          return s("path", {
            fill: `var(--${tone})`,
            d: `M${x} ${from}v${r - tall}q0 ${-r} ${r} ${-r}h${bar - 2 * r}q${r} 0 ${r} ${r}v${tall - r}z`,
          });
        });
      }),
      days.map((d, i) => i % every === 0 &&
        s("text", { x: left + slot * (i + 0.5), y: 256, "text-anchor": i ? "middle" : "start" }, day(d))),
      days.map((d, i) => s("rect", {
        class: "hit", x: left + slot * i, y: 0, width: slot, height: base,
        onpointerenter: () => show(i),
      }))),
    bubble);
}

function drawUsage() {
  const blocked = usageReady("Usage");
  if (blocked) return blocked;
  const { days, tokens, limits, notices } = store.usage.data;
  const rows = tokens.filter((r) => !ui.model || r.model === ui.model);
  const sums = new Map(days.map((d) => [d, { input: 0, cache: 0, output: 0 }]));
  const all = { input: 0, cache: 0, output: 0 };
  for (const row of rows)
    for (const key of Object.keys(all)) {
      sums.get(row.day)[key] += row[key];
      all[key] += row[key];
    }
  const keys = MEASURES[ui.measure][1];
  const shown = keys.reduce((n, key) => n + all[key], 0);
  return [
    head("Usage", "How much of each subscription is used, and where the tokens went."),
    notices.map((text) => notice(text)),
    h("section", { class: "sheet" },
      h("h3", null, "Subscription limits"),
      h("div", { class: "limits" }, limits.map(limit)),
      h("small", null, "Last values each provider reported. Claude needs the status-line snapshot described in the README.")),
    h("section", { class: "sheet" },
      h("h3", null, "Tokens per day"),
      h("div", { class: "bar" }, spanPicker(), modelPicker(tokens),
        choice("Count", "measure", Object.entries(MEASURES).map(([k, [label]]) => [k, label]))),
      rows.length
        ? [
            h("p", null, h("span", { class: "figure" }, compact(shown)), " tokens"),
            h("div", { class: "legend" }, keys.map((key) =>
              h("span", null, h("i", { class: `swatch ${SERIES[key][1]}` }),
                SERIES[key][0], h("span", { class: "muted" }, compact(all[key]))))),
            columns(days, days.map((d) => keys.map((k) => [SERIES[k][1], sums.get(d)[k]])), {
              format: compact,
              label: `Tokens per day, ${compact(shown)} in total`,
              tip: (i) => keys.map((k) =>
                `${SERIES[k][0]}  ${sums.get(days[i])[k].toLocaleString("en")}`).join("\n"),
            }),
            disclose("tokens", "Show as a table",
              table([["Day"], ["New input", "number"], ["Cached reads", "number"], ["Output", "number"]],
                days.filter((d) => rows.some((r) => r.day === d)).reverse().map((d) =>
                  [day(d), ...["input", "cache", "output"].map((k) =>
                    sums.get(d)[k].toLocaleString("en"))]), "tokens")),
          ]
        : empty("No tokens recorded for this choice. Try a longer period or all models."),
      h("small", null, "Counted from local Claude and Codex sessions, including ones outside T3. New input includes cache writes. This is an estimate, not an invoice.")),
  ];
}
function limit({ provider, name, seen }) {
  const title = `${provider}, ${name}`;
  if (!seen)
    return h("div", { class: "limit" }, h("p", null, h("b", null, title)),
      h("small", null, "Nothing reported yet"));
  const expired = since(seen.reset * 1000) >= 0;
  const close = !expired && seen.used >= 80;
  return h("div", { class: `limit ${expired ? "expired" : ""}` },
    h("p", null, h("b", null, title),
      close ? state("alert", `${seen.used}% used`) : h("span", null, `${seen.used}% used`)),
    h("meter", { min: 0, max: 100, high: 80, optimum: 0, value: seen.used, "aria-label": title }),
    h("small", null, expired
      ? `Window ended ${when(seen.reset)}. Last seen ${when(seen.at)}.`
      : `Resets ${when(seen.reset)}. Seen ${when(seen.at)}.`));
}

const TRENDS = {
  rate: ["Share completed", (r) => (100 * r.completed) / r.runs, (n) => `${Math.round(n)}%`, 100],
  median: ["Median time", (r) => r.median || 0, (n) => (n ? duration(n) : "0")],
  runs: ["Number of runs", (r) => r.runs, compact],
};
function drawModels() {
  const blocked = usageReady("Models");
  if (blocked) return blocked;
  const { days, runs, notices } = store.usage.data;
  const at = new Map(runs.filter((r) => r.model === ui.model).map((r) => [r.day, r]));
  const sum = at.get("");
  const [label, value, format, top] = TRENDS[ui.trend];
  const threads = store.live?.data || [];
  const period = new Map(runs.filter((r) => r.day === "" && r.model).map((r) => [r.model, r]));
  const models = [...new Set([...period.keys(), ...threads.map((t) => t.model || "Unknown")])];
  const counts = (model, ...states) => threads.filter((t) =>
    (t.model || "Unknown") === model && (!states.length || states.includes(t.status))).length;
  models.sort((a, b) => (period.get(b)?.runs || 0) - (period.get(a)?.runs || 0));
  return [
    head("Models", "How runs ended and how long they took. Finishing a run says nothing about the quality of the code."),
    notices.map((text) => notice(text)),
    h("section", { class: "sheet" },
      h("h3", null, "Runs per day"),
      h("div", { class: "bar" }, spanPicker(), modelPicker(runs),
        choice("Show", "trend", Object.entries(TRENDS).map(([k, [text]]) => [k, text]))),
      sum
        ? [
            h("p", null, h("span", { class: "figure" }, `${sum.completed} of ${sum.runs}`),
              ` runs finished, ${sum.failed} failed, ${sum.runs - sum.completed - sum.failed} stopped early`),
            columns(days, days.map((d) => [["blue", at.has(d) ? value(at.get(d)) : 0]]), {
              top, format, label: `${label} per day`,
              tip: (i) => {
                const r = at.get(days[i]);
                return r
                  ? `${r.completed} of ${r.runs} finished, ${r.failed} failed\nMedian time ${duration(r.median)}`
                  : "No runs";
              },
            }),
            disclose("trend", "Show as a table",
              table([["Day"], ["Runs", "number"], ["Finished", "number"], ["Failed", "number"], ["Median time", "number"]],
                days.filter((d) => at.has(d)).reverse().map((d) => {
                  const r = at.get(d);
                  return [day(d), r.runs, r.completed, r.failed, duration(r.median)];
                }), "trend")),
          ]
        : empty("No finished runs for this choice. Try a longer period or all models.")),
    h("section", { class: "sheet" },
      h("h3", null, "By model"),
      models.length
        ? [h("div", { class: "bar" }, search("name", "Find a model")),
          filtered("name", [["Model"], ["Runs", "number"], ["Finished", "number"], ["Failed", "number"], ["Median time", "number"],
            ["Open threads", "number"], ["Active", "number"], ["Last run finished", "number"], ["Last run failed", "number"]],
          models.map((m) => {
            const r = period.get(m);
            return [m, r?.runs || 0, r?.completed || 0, r?.failed || 0, duration(r?.median),
              counts(m), counts(m, ...LIVE.filter((x) => x !== "waiting")),
              counts(m, "completed"), counts(m, "failed")];
          }), "models")]
        : empty("No threads yet."),
      h("small", null, "The first columns count every run in the period, archived threads included. The open thread columns count the latest run of each thread, delegates included.")),
  ];
}

function drawChecks() {
  const title = head("Checks", "Results of the local code checks and mutation tests.");
  const blocked = waitFor("checks");
  if (blocked) return [title, blocked];
  const { quality, mutations } = store.checks.data;
  return [
    title,
    quality.length + mutations.length > 0 &&
      h("div", { class: "bar" }, search("check", "Search project, result or report")),
    h("section", { class: "sheet" },
      h("h3", null, "Code checks"),
      quality.length
        ? filtered("check", [["Project"], ["Result", "fixed"], ["Files", "number"], ["Lint findings", "number"], ["Architecture findings", "number"], ["When", "fixed number"]],
          quality.map((c) => [c.project, c.ok ? state("pass") : state("alert", "Needs review"),
            c.files, c.lint, c.architecture, when(c.at)]), "quality")
        : empty("No checks yet. Run quality.py in a repository and the result appears here."),
      quality.length === 100 && h("small", null, "The latest 100 checks.")),
    h("section", { class: "sheet" },
      h("h3", null, "Mutation tests"),
      h("p", { class: "muted" }, "Small faults are added to the code. A good test suite catches them. A fault that survives needs a look."),
      mutations.length
        ? filtered("check", [["Report"], ["Result", "fixed"], ["Modules", "number"], ["Caught", "number"], ["Survived", "number"], ["Errors and timeouts", "number"]],
          mutations.map(([name, modules, caught, survived, errors, controls]) => {
            const stamp = name.match(/^run-(\d{13})\d{6}\.jsonl$/)?.[1];
            return [h("span", { title: name }, stamp ? when(stamp / 1000) : name),
              controls === "Checked" ? state("pass", "Complete") : state("alert", "Incomplete"),
              modules, caught, survived, errors];
          }), "mutations", mutations)
        : empty("No reports yet. Run quality.py with --mutate to create one.")),
  ];
}

function drawMap(source = "threads", chosen) {
  const threads = source === "threads";
  const graph = store.graph || {};
  const title = head("Map", "Pick any neighbour to move to it.");
  const controls = h("section", { class: "sheet" },
    h("div", { class: "bar" },
      h("div", { class: "scopes", role: "group", "aria-label": "Map of" },
        [["threads", "Agent threads"], ["code", "Code imports"]].map(([key, label]) =>
          h("button", { id: `map-${key}`, "aria-pressed": String(source === key), onclick: () => go("map", key) }, label))),
      !threads && [
        h("label", { class: "grow" }, "A Git project you trust",
          h("input", {
            id: "root", list: "roots", value: ui.root,
            oninput: (event) => { ui.root = event.target.value; },
            onkeydown: (event) => { if (event.key === "Enter") openGraph(); },
          })),
        h("datalist", { id: "roots" }, (store.projects?.data || []).map((p) =>
          h("option", { value: p.path }, p.name))),
        h("button", { class: "button", id: "load-map", disabled: Boolean(graph.loading), onclick: openGraph },
          graph.loading ? "Loading…" : "Map it"),
      ],
      search("find", threads ? "Find a thread" : "Find a file",
        () => byId("hits")?.querySelector("button").click()),
      chosen && h("button", { class: "button", id: "map-back", onclick: () => history.back() }, "Back")));
  const blocked = threads ? waitFor("live") : null;
  if (blocked) return [title, controls, blocked];
  if (!threads && !graph.data)
    return [title, controls, graph.error ? notice(graph.error, true)
      : empty(graph.loading ? "Reading imports. A large project can take a minute." : "Choose a project to see which files import each other.")];

  const names = {};
  const notes = {};
  const words = {};
  let edges;
  if (threads) {
    edges = Object.fromEntries(store.live.data.map((t) => [t.id, []]));
    for (const t of store.live.data) {
      names[t.id] = nameOf(t);
      notes[t.id] = [t.project, t.model || "Unknown model", labelFor(t.status), ago(t.updated)].join(", ");
      words[t.id] = threadWords(t);
      edges[t.parent]?.push(t.id);
    }
  } else edges = graph.data.edges;
  const keys = Object.keys(edges);
  if (!keys.length)
    return [title, controls, empty(threads ? "No threads yet." : "No JavaScript, TypeScript or Python files found here.")];
  const incoming = Object.fromEntries(keys.map((k) => [k, []]));
  for (const key of keys) for (const to of edges[key]) incoming[to]?.push(key);
  const weight = (k) => edges[k].length + incoming[k].length;
  const focus = edges[chosen] ? chosen : keys.reduce((a, b) => (weight(b) > weight(a) ? b : a));
  const name = (k) => names[k] || k;
  const pick = (k) => { ui.find = ""; go("map", source, k); };
  const node = (k, place) => h("button", {
    class: `node ${k === focus ? "focus" : ""}`, id: `${place}-${k}`, title: name(k), onclick: () => pick(k),
  }, name(k));
  const find = ui.find.trim().toLowerCase();
  const exact = (k) => name(k).toLowerCase() === find;
  const hits = find ? keys.filter((k) => has("find", ...(words[k] || [k]), notes[k] || ""))
    .sort((a, b) => exact(b) - exact(a)) : [];
  const [before, after] = [incoming[focus], edges[focus]];
  const middle = Math.min(6, Math.max(0, (Math.max(before.length, after.length) - 1) / 2));
  const wires = (items, left) => s("svg", { "aria-hidden": "true" }, items.map((_, i) => {
    const [a, b] = [i * 44 + 22, middle * 44 + 22];
    return s("path", { d: left ? `M0 ${a}C30 ${a} 30 ${b} 60 ${b}` : `M0 ${b}C30 ${b} 30 ${a} 60 ${a}` });
  }));
  const side = (items, place) => h("ul", null, items.map((k) => h("li", null, node(k, place))));
  const gap = h("li", null);
  gap.style.height = `${middle * 44}px`;
  return [
    title, controls,
    find && h("section", { class: "sheet" }, hits.length
      ? [h("p", { class: "muted" }, `${plural(hits.length, "match", "matches")}. Enter opens the first.`),
          h("ul", { class: "rows hits", id: "hits", "data-keep": "hits" }, hits.map((k) => h("li", null,
            h("button", { class: "row", id: `hit-${k}`, onclick: () => pick(k) },
              h("b", null, name(k)), notes[k] && h("small", null, notes[k])))))]
      : empty("Nothing matches this search.")),
    h("section", { class: "sheet" },
      h("p", { class: "muted" }, threads
        ? `${plural(keys.length, "thread")}, ${plural(keys.flatMap((k) => edges[k]).length, "link")}`
        : `${graph.data.name}: ${plural(keys.length, "file")}, ${plural(keys.flatMap((k) => edges[k]).length, "import")}`),
      h("div", { class: "scroll", "data-keep": "map" }, h("div", { class: "map" },
        h("h3", null, threads ? "Started by" : `Imported by ${before.length}`),
        h("span"), h("h3", null, "Selected"), h("span"),
        h("h3", null, threads ? `Started ${after.length}` : `Imports ${after.length}`),
        before.length ? side(before, "in") : empty(threads ? "You" : "Nothing"),
        wires(before, true),
        h("ul", null, gap, h("li", null, node(focus, "at"))),
        wires(after, false),
        after.length ? side(after, "out") : empty("Nothing"))),
      threads && h("a", { class: "link", id: "to-thread", href: link("threads", focus) }, "Open this thread")),
  ];
}
function openGraph() {
  store.graph = {};
  if (route()[2]) go("map", "code");
  load("graph", `graph?root=${encodeURIComponent(ui.root.trim())}`);
}

function enter() {
  const [view] = route();
  say("");
  for (const name of Object.keys(VIEWS[view][2]))
    if (!store[name]?.data) load(name);
  render();
}
byId("confirm-cancel").onclick = () => byId("confirm").close();
addEventListener("hashchange", enter);
addEventListener("keydown", (event) => {
  const view = route()[0];
  if (event.key === "Escape" && !byId("confirm").open && ["threads", "memory"].includes(view))
    go(view);
});
let width = innerWidth;
addEventListener("resize", () => {
  if (width !== innerWidth) render();
  width = innerWidth;
});
load("live");
enter();
listen();
