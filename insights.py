"""Interactive, local dashboard views."""

import json
import subprocess
import sys
import time
import tkinter as tk
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, ttk

import metrics

BG = "#10151e"
CARD = "#192231"
TEXT = "#eef3fb"
DIM = "#a4b4ca"
GREEN = "#65e1b8"
BLUE = "#93baff"
AMBER = "#ffc987"
FONT = "Segoe UI"
MODES = ("Tokens", "Subscriptions", "Model trends", "Dependencies")


def compact(n):
    for scale, suffix in [(1e9, "B"), (1e6, "M"), (1e3, "k")]:
        if n >= scale:
            return f"{n / scale:.2f}{suffix}"
    return f"{n:,}"


def scan(folder):
    options = dict(
        cwd=folder,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        timeout=120,
    )
    folder = Path(
        subprocess.check_output(["git", "rev-parse", "--show-toplevel"], **options)
        .decode()
        .strip()
    )
    options["cwd"] = folder
    paths = subprocess.check_output(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        **options,
    )
    script = Path(__file__).resolve().parent / "lab/architecture.py"
    code = "import runpy,sys,json;paths=set(sys.stdin.buffer.read().decode().split(chr(0)))-{''};print(json.dumps({k:sorted(v) for k,v in runpy.run_path(sys.argv[1])['dependency_graph'](paths,paths)[1].items()}))"
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        exe = exe.with_name("python.exe")
    output = subprocess.check_output(
        [exe, "-I", "-c", code, script], input=paths, **options
    )
    return folder, json.loads(output)


class Panel:
    def __init__(self, desk):
        self.desk = desk
        self.worker = ThreadPoolExecutor(max_workers=1)
        self.win = tk.Toplevel(desk.root, bg=BG)
        self.win.bind(
            "<Destroy>",
            lambda e: (
                self.worker.shutdown(wait=False, cancel_futures=True)
                if e.widget is self.win
                else None
            ),
        )
        self.win.title("Agent Workbench   /   Insights")
        self.win.geometry("1100x715")
        self.win.minsize(940, 620)
        self.cache = {}
        self.tokens = {}
        self.runs = {}
        self.quotas = {}
        self.errors = []
        self.graph = {}
        self.repo = None
        self.focus = None
        self.back = []
        self.loading = False
        self.mode = MODES[0]
        head = self.bar()
        self.tabs = {
            name: desk.button(head, name, lambda m=name: self.switch(m))
            for name in MODES
        }
        self.reload = desk.button(head, "Refresh", self.refresh)
        self.controls = self.bar()
        self.span = tk.StringVar(value="30 days")
        self.model = tk.StringVar(value="All models")
        self.metric = tk.StringVar()
        self.summary = tk.Label(
            self.win, bg=BG, fg=TEXT, font=(FONT, 14, "bold"), anchor="w"
        )
        self.summary.pack(fill="x", padx=22, pady=12)
        self.hint = tk.Label(
            self.win,
            bg=BG,
            fg=DIM,
            font=(FONT, 10),
            anchor="w",
            justify="left",
            wraplength=910,
        )
        self.hint.pack(side="bottom", fill="x", padx=22, pady=10)
        box = self.bar(True)
        self.canvas = tk.Canvas(box, bg=CARD, highlightthickness=0)
        self.scroll = ttk.Scrollbar(box, command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.scroll.set)
        self.scroll.pack(side="right", fill="y")
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda _: self.draw())
        self.canvas.bind(
            "<MouseWheel>",
            lambda e: self.canvas.yview_scroll(-1 if e.delta > 0 else 1, "units"),
        )
        self.switch(self.mode)
        self.refresh()
        self.win.after(60000, self.tick)
        self.follow_agents()

    def follow_agents(self):
        if self.mode == "Dependencies" and not self.repo:
            self.draw()
            self.suggest()
        self.win.after(5000, self.follow_agents)

    def bar(self, expand=False):
        f = tk.Frame(self.win, bg=BG)
        f.pack(fill="both" if expand else "x", expand=expand, padx=20, pady=(14, 0))
        return f

    def tick(self):
        if self.mode != "Dependencies":
            self.refresh()
        elif not self.repo:
            self.draw()
            self.suggest()
        self.win.after(60000, self.tick)

    def refresh(self):
        if self.loading:
            return
        if self.mode == "Dependencies" and self.repo:
            self.load_repo(self.repo)
            return

        def read():
            errors = []
            try:
                t, q, bad = metrics.history(
                    self.cache, self.desk.folder.parent / "local"
                )
            except Exception as ex:
                t, q, bad = {}, {}, 0
                errors.append("Usage unavailable: " + type(ex).__name__)
            if bad:
                errors.append(f"{bad} malformed or unreadable records")
            try:
                r = metrics.performance(self.desk.db)
            except Exception as ex:
                r = {}
                errors.append("T3 unavailable: " + type(ex).__name__)
            return t, q, r, errors

        def update(data):
            self.tokens, self.quotas, self.runs, self.errors = data
            if self.mode != "Dependencies":
                self.controls_for_mode()
            else:
                self.suggest()

        self.background(read, update)

    def background(self, fn, done):
        if self.loading:
            self.hint.config(
                text="A refresh is running. Choose the repository again after it finishes."
            )
            return
        self.loading = True
        self.reload.config(text="Loading…", state="disabled")
        future = self.worker.submit(fn)

        def check():
            if not future.done():
                self.win.after(120, check)
                return
            self.loading = False
            self.reload.config(text="Refresh", state="normal")
            if future.exception():
                self.hint.config(
                    text="Could not load data. Check repository, dependencies and access. "
                    + type(future.exception()).__name__
                )
                return
            done(future.result())
            self.draw()

        check()

    def switch(self, mode):
        self.mode = mode
        for k, b in self.tabs.items():
            b.config(bg=GREEN if k == mode else "#25344b", fg=BG if k == mode else TEXT)
        self.metric.set("All tokens" if mode == "Tokens" else "Completion rate")
        self.model.set("All models")
        self.canvas.yview_moveto(0)
        self.draw()
        self.controls_for_mode()
        self.draw()

    def menu(self, var, values, width):
        c = ttk.Combobox(
            self.controls,
            textvariable=var,
            values=values,
            state="readonly",
            width=width,
        )
        c.pack(side="left", padx=(0, 10))
        c.bind("<<ComboboxSelected>>", lambda _: self.draw())
        return c

    def controls_for_mode(self):
        for child in self.controls.winfo_children():
            child.destroy()
        if self.mode in ("Tokens", "Model trends"):
            self.menu(self.span, ["7 days", "30 days", "90 days", "365 days"], 12)
            models = sorted(
                {
                    k[-1]
                    for k in (self.tokens if self.mode == "Tokens" else self.runs)
                    if k[-1]
                }
            )
            self.menu(self.model, ["All models", *models], 32)
            self.menu(
                self.metric,
                ["All tokens", "Exclude cache reads", "Output only"]
                if self.mode == "Tokens"
                else ["Completion rate", "Median duration", "Run count"],
                23,
            )
        elif self.mode == "Dependencies":
            for title, fn in [
                ("Agent tree", self.agents),
                ("Choose repository", self.pick),
                ("Back", self.previous),
            ]:
                self.desk.button(self.controls, title, fn)
            self.search = ttk.Combobox(self.controls, width=55)
            self.search.pack(side="left", padx=8)
            self.search.bind(
                "<KeyRelease>",
                lambda e: self.suggest() if e.keysym != "Return" else None,
            )
            self.search.bind("<<ComboboxSelected>>", lambda _: self.choose())
            self.search.bind("<Return>", lambda _: self.choose())
            self.suggest()

    def text(self, x, y, s, color=TEXT, size=10, bold=False, anchor="w", **kw):
        return self.canvas.create_text(
            x,
            y,
            text=s,
            fill=color,
            anchor=anchor,
            font=(FONT, size, "bold" if bold else "normal"),
            **kw,
        )

    def draw(self):
        c = self.canvas
        c.delete("all")
        c.unbind("<Motion>")
        c.unbind("<Leave>")
        self.w = max(c.winfo_width(), 840)
        self.h = max(c.winfo_height(), 350)
        c.configure(scrollregion=(0, 0, self.w, self.h))
        if self.mode == "Dependencies":
            self.network()
        elif self.mode == "Subscriptions":
            self.limits()
        else:
            self.chart()
        if self.errors and self.mode != "Dependencies":
            self.hint.config(text=" • ".join(self.errors))

    def limits(self):
        self.summary.config(text="Provider usage windows")
        now = time.time()
        y = 35
        for provider in ("Codex", "Claude"):
            self.text(28, y, provider, BLUE, 14, True)
            y += 44
            for name in ["5 hours", "7 days"] + sorted(
                k[1]
                for k in self.quotas
                if k[0] == provider and k[1] not in ("5 hours", "7 days")
            ):
                self.text(28, y, name, DIM, 11)
                snapshot = self.quotas.get((provider, name))
                if not snapshot:
                    self.text(175, y, "No provider snapshot yet", DIM)
                else:
                    at, value, reset = snapshot
                    expired = now >= reset
                    color = DIM if expired else AMBER if value >= 80 else GREEN
                    edge = self.w - 380
                    self.canvas.create_rectangle(
                        165, y - 6, edge, y + 6, fill="#33435b", outline=""
                    )
                    self.canvas.create_rectangle(
                        165,
                        y - 6,
                        165 + (edge - 165) * value / 100,
                        y + 6,
                        fill=color,
                        outline="",
                    )
                    self.text(edge + 12, y, f"{value:g}%", color, 12, True)
                    fmt = lambda s: datetime.fromtimestamp(s).strftime("%b %d, %H:%M")
                    self.text(
                        edge + 90,
                        y - 10,
                        ("Expired " if expired else "Resets ") + fmt(reset),
                        color,
                    )
                    self.text(edge + 90, y + 11, "Observed " + fmt(at), DIM, 9)
                y += 65
            y += 16
        self.canvas.configure(scrollregion=(0, 0, self.w, max(self.h, y)))
        self.hint.config(
            text="Last reported utilization, local time. Expired snapshots are historical. Claude requires a status-line snapshot. No spending or quota inferred from tokens."
        )

    def chart(self):
        tokens = self.mode == "Tokens"
        days = metrics.period(int(self.span.get().split()[0]))
        metric = self.metric.get()
        data = defaultdict(Counter if tokens else list)
        for key, values in (self.tokens if tokens else self.runs).items():
            if key[0] not in days or self.model.get() not in ("All models", key[-1]):
                continue
            if tokens:
                data[key[0]].update(values)
            else:
                data[key[0]].extend(values)
        if not data:
            self.summary.config(
                text="Loading local counters…"
                if self.loading
                else "No observations for this selection"
            )
            self.hint.config(
                text="Select another time range or model. Missing days are not treated as failures."
            )
            return
        if tokens:
            keys = {
                "All tokens": ["input", "cache", "output"],
                "Exclude cache reads": ["input", "output"],
                "Output only": ["output"],
            }[metric]
            colors = {"input": BLUE, "cache": "#8273e5", "output": GREEN}
            total = sum(data.values(), Counter())
            self.summary.config(
                text=compact(sum(total[k] for k in keys))
                + " tokens   /   "
                + self.model.get()
            )
            parts = [[data[d][k] for k in keys] for d in days]
            series = [colors[k] for k in keys]
            for i, k in enumerate(keys):
                self.text(
                    29 + i * 250,
                    30,
                    {
                        "input": "Input + writes",
                        "cache": "Cached reads",
                        "output": "Output",
                    }[k]
                    + "   "
                    + compact(total[k]),
                    colors[k],
                    11,
                    True,
                )
            unit = ""
            hint = "Codex and Claude local sessions, including activity outside T3. Hover for exact counts. Cached reads are included by default."
        else:
            n, ok, fail, lat = metrics.trend([r for v in data.values() for r in v])
            self.summary.config(
                text=f"{ok}/{n} completed   ·   {fail} failed   ·   {n - ok - fail} other endings"
            )
            unit = {"Completion rate": "%", "Median duration": "s", "Run count": ""}[
                metric
            ]
            self.text(28, 30, metric + "   /   " + self.model.get(), GREEN, 11, True)
            parts = []
            for day in days:
                count, finished, _, duration = metrics.trend(data[day])
                parts.append(
                    [
                        100 * finished / count
                        if unit == "%" and count
                        else (duration or 0)
                        if unit == "s"
                        else count
                    ]
                )
            series = [GREEN]
            hint = "T3 terminal runs by start date. Duration is median elapsed seconds for completions. Completion does not measure code correctness."
        self.hint.config(text=hint)
        high = 100 if unit == "%" else max(1, max(map(sum, parts)))
        base = self.h - 68
        step = (self.w - 113) / len(days)
        for i in range(5):
            y = base - (base - 66) * i / 4
            self.canvas.create_line(84, y, self.w - 26, y, fill="#304058")
            self.text(75, y, compact(round(high * i / 4, 1)) + unit, DIM, 9, anchor="e")

        def hover(d):
            if tokens:
                v = data[d]
                detail = (
                    "    ".join(f"{k} {v[k]:,}" for k in keys)
                    if v
                    else "No observations"
                )
            else:
                n, ok, f, lat = metrics.trend(data[d])
                detail = f"{ok}/{n} completed   {f} failed" if n else "No observations"
                if lat is not None:
                    detail += f"   Median {lat:.1f}s"
            self.hint.config(text=f"{d}     {detail}")

        for i, (d, values) in enumerate(zip(days, parts)):
            x = 84 + i * step
            y = base
            tag = "bar" + str(i)
            self.canvas.create_rectangle(
                x, 52, x + step, base + 1, outline="", fill="", tags=tag
            )
            for v, color in zip(values, series):
                dy = v / high * (base - 66)
                if v:
                    self.canvas.create_rectangle(
                        x + step * 0.09,
                        y - dy,
                        x + step * 0.91,
                        y,
                        fill=color,
                        outline="",
                        tags=tag,
                    )
                y -= dy
            self.canvas.tag_bind(tag, "<Enter>", lambda e, d=d: hover(d))
            if i % max(1, len(days) // 7) == 0 and i < len(days) - len(days) // 14:
                self.text(
                    x + step / 2,
                    base + 23,
                    d.strftime("%b %d"),
                    DIM,
                    9,
                    anchor="center",
                )
        self.canvas.bind(
            "<Motion>",
            lambda e: (
                hover(days[int((e.x - 84) / step)]) if 84 <= e.x < self.w - 29 else None
            ),
        )
        self.canvas.bind("<Leave>", lambda _: self.hint.config(text=hint))

    def agents(self):
        self.repo = None
        self.focus = None
        self.back.clear()
        self.search.set("")
        self.draw()
        self.suggest()

    def pick(self):
        folder = filedialog.askdirectory(
            parent=self.win, title="Choose a trusted Git project"
        )
        if folder:
            self.load_repo(Path(folder))

    def load_repo(self, root):
        def loaded(result):
            self.repo, self.graph = result
            self.back.clear()
            if self.mode == "Dependencies":
                self.search.set("")
                self.draw()
                self.suggest()

        self.background(lambda: scan(root), loaded)

    def suggest(self):
        query = self.search.get().casefold()
        self.options = {
            v: k for k, v in getattr(self, "names", {}).items() if query in v.casefold()
        }
        self.search["values"] = list(self.options)[:200]

    def choose(self):
        self.suggest()
        key = self.options.get(
            self.search.get(), next(iter(self.options.values()), None)
        )
        if key:
            self.jump(key)

    def previous(self):
        if self.back:
            self.focus = self.back.pop()
            self.canvas.yview_moveto(0)
            self.draw()

    def jump(self, key):
        if key != self.focus and self.focus:
            self.back.append(self.focus)
        self.focus = key
        self.search.set("")
        self.suggest()
        self.canvas.yview_moveto(0)
        self.draw()

    def network(self):
        if self.repo:
            edges = self.graph
            self.names = {p: p for p in sorted(edges)}
            title = self.repo.name
            left, right = "Imported by", "Imports"
        else:
            rows = self.desk.rows
            edges = {k: [] for k in rows}
            for key, item in rows.items():
                if item["parent"] in edges:
                    edges[item["parent"]].append(key)
            self.names = {
                k: f"{i + 1}  {r['title']}   /   {r['status']}"
                for i, (k, r) in enumerate(rows.items())
            }
            title = "T3 lineage"
            left, right = "Parent", "Children"
        incoming = defaultdict(list)
        for key, targets in edges.items():
            for target in targets:
                incoming[target].append(key)
        self.summary.config(
            text=f"{title}    /    {len(edges)} nodes    ·    {sum(map(len, edges.values()))} links"
        )
        if not edges:
            self.hint.config(
                text="No local graph found. Choose a trusted Git checkout with JS, TS or Python sources."
            )
            return
        if self.focus not in edges:
            self.focus = max(edges, key=lambda k: len(edges[k]) + len(incoming[k]))
        focus = self.focus
        parents = incoming[focus]
        children = edges[focus]
        mid = self.w / 2
        center = min(self.h / 2, 105 + max(len(parents), len(children)) * 24)
        height = max(self.h, 135 + max(len(parents), len(children)) * 57)
        self.canvas.configure(scrollregion=(0, 0, self.w, height))
        self.hint.config(
            text="Click any neighbor to refocus. Type part of a name and press Enter. Scroll for more links."
        )

        def node(k, x, y, color):
            tag = "n" + str(len(self.canvas.find_all()))
            width = self.w * 0.142
            self.canvas.create_rectangle(
                x - width,
                y - 21,
                x + width,
                y + 21,
                outline=color,
                width=1,
                fill="#233149",
                tags=tag,
            )
            name = self.names[k]
            label = (
                name
                if len(name) <= 34
                else ("…" + name[-32:] if self.repo else name[:32] + "…")
            )
            self.text(
                x, y, label, color, 9, True, "center", tags=tag, width=width * 1.95
            )
            self.canvas.tag_bind(tag, "<Button-1>", lambda _: self.jump(k))
            self.canvas.tag_bind(tag, "<Enter>", lambda _: self.hint.config(text=name))

        for group, x, label, color, direction in [
            (parents, self.w * 0.17, left, BLUE, -1),
            (children, self.w * 0.83, right, GREEN, 1),
        ]:
            self.text(x, 32, f"{label}  ·  {len(group)}", color, 11, True, "center")
            for i, key in enumerate(group):
                y = 88 + i * 57
                a = mid + direction * self.w * 0.142
                b = x - direction * self.w * 0.142
                self.canvas.create_line(
                    a,
                    center,
                    (a + b) / 2,
                    center,
                    (a + b) / 2,
                    y,
                    b,
                    y,
                    smooth=True,
                    fill=color,
                    arrow="last" if direction > 0 else "first",
                )
                node(key, x, y, color)
        self.text(mid, 32, "Selected", TEXT, 11, True, "center")
        node(focus, mid, center, AMBER)
        if not parents and not children:
            self.text(mid, center + 62, "No resolved links", DIM, 10, False, "center")
