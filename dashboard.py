"""Local desktop monitor. No web service, telemetry or background daemon."""

import tkinter as tk
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, ttk

import activity
import agent_health
import insights

BG = "#10151e"
CARD = "#192231"
TEXT = "#eef3fb"
DIM = "#a4b4ca"
GREEN = "#65e1b8"
BLUE = "#93baff"
AMBER = "#ffc987"
FONT = "Segoe UI"


def label(parent, text="", size=10, color=TEXT, bold=False, **kw):
    return tk.Label(
        parent,
        text=text,
        bg=parent["bg"],
        fg=color,
        font=(FONT, size, "bold" if bold else "normal"),
        anchor="w",
        **kw,
    )


def stamp(value):
    try:
        return (
            datetime.fromisoformat(value.replace("Z", "+00:00"))
            .astimezone()
            .strftime("%b %d   %H:%M")
        )
    except (AttributeError, ValueError):
        return "—"


class Desk:
    def __init__(self, root, db=activity.DB, folder=None):
        self.root, self.db = root, db
        self.folder = folder or Path(__file__).resolve().parent / "lab"
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.busy = False
        self.rows = {}
        self.mode = "Threads"
        self.ready = False
        root.title("Agent Workbench")
        root.geometry("1120x720")
        root.minsize(1000, 570)
        root.configure(bg=BG)
        root.protocol("WM_DELETE_WINDOW", self.close)
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(
            "Treeview",
            background=CARD,
            fieldbackground=CARD,
            foreground=TEXT,
            rowheight=34,
            borderwidth=0,
            font=(FONT, 10),
        )
        style.configure(
            "Treeview.Heading",
            background="#243147",
            foreground=DIM,
            borderwidth=0,
            padding=8,
            font=(FONT, 9, "bold"),
        )
        style.map(
            "Treeview",
            background=[("selected", "#2f4868")],
            foreground=[("selected", "white")],
        )
        style.map("Treeview.Heading", background=[("active", "#324259")])
        top = self.bar()
        label(top, "Agent Workbench", 19, TEXT, True).pack(side="left")
        self.indicator = label(top, "Connecting", 10, GREEN)
        self.indicator.pack(side="right")
        self.analysis = None
        self.button(top, "Insights  /  Graph", self.open_insights)
        self.cards = []
        cards = self.bar()
        for i, name in enumerate(
            ("RUNNING / QUEUED", "WAITING", "DELEGATED", "FAILED")
        ):
            cards.columnconfigure(i, weight=1, uniform="metric")
            box = tk.Frame(cards, bg=CARD, padx=15, pady=10)
            box.grid(row=0, column=i, sticky="ew", padx=(0, 8 if i < 3 else 0))
            label(box, name, 9, DIM, True).pack(anchor="w")
            val = label(box, "—", 20, [GREEN, AMBER, BLUE, AMBER][i], True)
            val.pack(anchor="w")
            self.cards.append(val)
        nav = self.bar()
        self.tabs = {}
        for title in (
            "Threads",
            "Active",
            "Delegates",
            "Health",
            "Models",
            "Quality",
            "Mutation runs",
        ):
            self.tabs[title] = self.button(
                nav, title, lambda name=title: self.switch(name)
            )
        self.query = tk.StringVar()
        self.query.trace_add("write", lambda *_: self.draw())
        tk.Entry(
            nav,
            textvariable=self.query,
            bg=CARD,
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
            font=(FONT, 11),
            width=20,
        ).pack(side="right", ipady=6)
        label(nav, "Filter  ", 10, DIM).pack(side="right")
        frame = self.bar(expand=True)
        self.grid = ttk.Treeview(frame, show="headings", selectmode="browse")
        scroll = ttk.Scrollbar(frame, command=self.grid.yview)
        self.grid.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.grid.pack(side="left", fill="both", expand=True)
        self.grid.bind("<<TreeviewSelect>>", lambda _: self.selection())
        for state, color in [
            ("running", GREEN),
            ("waiting", AMBER),
            ("failed", AMBER),
            ("queued", BLUE),
            ("starting", GREEN),
        ]:
            self.grid.tag_configure(state, foreground=color)
        self.note = label(root, "", 10, DIM)
        self.note.pack(fill="x", padx=24, pady=(10, 0))
        self.composer = self.bar()
        self.message = tk.Text(
            self.composer,
            height=2,
            bg=CARD,
            fg=TEXT,
            insertbackground=TEXT,
            font=(FONT, 11),
            relief="flat",
            padx=10,
            pady=8,
            wrap="word",
        )
        self.message.pack(side="left", fill="x", expand=True, padx=(0, 10))
        self.submit = self.button(self.composer, "Send instruction", self.confirm)
        self.stop = self.button(
            self.composer, "Request stop", lambda: self.confirm(True)
        )
        self.status = label(root, "", 9, DIM)
        self.status.pack(fill="x", padx=24, pady=(8, 14))
        self.switch("Threads")
        self.refresh()

    def bar(self, expand=False):
        f = tk.Frame(self.root, bg=BG)
        f.pack(fill="both" if expand else "x", expand=expand, padx=24, pady=(14, 0))
        return f

    def button(self, bar, text, action):
        b = tk.Button(
            bar,
            text=text,
            command=action,
            relief="flat",
            borderwidth=0,
            bg="#25344b",
            fg=TEXT,
            activebackground=BLUE,
            activeforeground=BG,
            padx=8,
            pady=7,
            font=(FONT, 10, "bold"),
            cursor="hand2",
        )
        b.pack(side="left", padx=(0, 5))
        return b

    def open_insights(self):
        if self.analysis and self.analysis.win.winfo_exists():
            self.analysis.win.lift()
            return
        self.analysis = insights.Panel(self)

    def switch(self, mode):
        self.mode = mode
        for k, b in self.tabs.items():
            b.configure(bg=GREEN if k == mode else CARD, fg=BG if k == mode else TEXT)
        fields = {
            "Quality": [
                ("Project", 200),
                ("Time", 125),
                ("Files", 64),
                ("Lint", 64),
                ("Architecture", 115),
                ("Result", 70),
            ],
            "Health": [
                ("Thread", 235),
                ("Project", 135),
                ("State", 92),
                ("Elapsed", 85),
                ("Wait", 70),
                ("Quiet", 80),
                ("Signal", 235),
            ],
            "Models": [
                ("Model", 280),
                ("Threads", 88),
                ("Active", 88),
                ("Completed", 96),
                ("Failed", 80),
            ],
            "Mutation runs": [
                ("Report", 260),
                ("Modules", 72),
                ("Killed", 72),
                ("Survived", 80),
                ("Errors", 70),
                ("Controls", 96),
            ],
        }.get(
            mode,
            [
                ("Thread", 275),
                ("Project", 130),
                ("Model", 140),
                ("State", 84),
                ("Updated", 113),
            ],
        )
        self.grid.configure(columns=[k for k, _ in fields])
        for name, w in fields:
            self.grid.heading(name, text=name, anchor="w")
            self.grid.column(name, width=w, minwidth=52)
        self.query.set("")
        self.draw()

    def refresh(self):
        try:
            self.rows = {r["id"]: r for r in activity.threads(self.db)}
            self.indicator.config(
                text="●   Local data    " + datetime.now().strftime("%H:%M:%S"),
                fg=GREEN,
            )
            self.ready = True
        except Exception as e:
            self.rows = {}
            self.ready = False
            self.indicator.config(text="T3 unavailable • " + type(e).__name__, fg=AMBER)
        counts = Counter(r["status"] for r in self.rows.values())
        numbers = [
            sum(counts[s] for s in activity.ACTIVE),
            counts["waiting"],
            sum(r["kind"] == "subagent" for r in self.rows.values()),
            counts["failed"],
        ]
        for card, num in zip(self.cards, numbers):
            card.config(text=num if self.ready else "—")
        self.draw()
        self.root.after(5000, self.refresh)

    def draw(self):
        if not hasattr(self, "grid"):
            return
        sel = self.grid.selection()
        top = self.grid.yview()[0] if self.grid.get_children() else 0
        self.grid.delete(*self.grid.get_children())
        q = self.query.get().strip().casefold()

        def add(key, values, status=""):
            if q in " ".join(map(str, values)).casefold():
                self.grid.insert("", "end", iid=key, values=values, tags=(status,))

        if self.mode == "Health":
            try:
                health = agent_health.scan(self.db)
                self.health_note = "Live runs and flagged latest runs within 30 days. Quiet means no recorded activity. Inspect in T3 before acting."
                for r in health:
                    add(
                        "health:" + r["id"],
                        (
                            r["title"],
                            r["project"],
                            r["status"],
                            f"{r['seconds'] // 60}m",
                            f"{r['wait_pct']:g}%",
                            f"{r['quiet_seconds'] // 60}m",
                            ", ".join(r["flags"]) or "No alert",
                        ),
                        "waiting" if r["flags"] else "",
                    )
            except (ValueError, TypeError, OSError, agent_health.sqlite3.Error) as exc:
                self.health_note = (
                    "Timing data unavailable (" + type(exc).__name__ + ")"
                )
        elif self.mode == "Quality":
            for i, r in enumerate(
                activity.checks(self.folder.parent / "local/checks.jsonl")
            ):
                add(
                    "check" + str(i),
                    (
                        r["project"],
                        datetime.fromtimestamp(r["at"]).strftime("%b %d   %H:%M"),
                        r["files"],
                        r["lint"],
                        r["architecture"],
                        "Pass" if r["ok"] else "Review",
                    ),
                )
        elif self.mode == "Mutation runs":
            for i, report in enumerate(activity.reports(self.folder)):
                add("report" + str(i), report)
        elif self.mode == "Models":
            counts = {}
            for r in self.rows.values():
                counts.setdefault(r["model"] or "Unknown", Counter())[r["status"]] += 1
            for model, c in sorted(counts.items(), key=lambda t: -sum(t[1].values())):
                add(
                    "model" + model,
                    (
                        model,
                        sum(c.values()),
                        sum(c[k] for k in activity.ACTIVE),
                        c["completed"],
                        c["failed"],
                    ),
                )
        else:
            for key, r in self.rows.items():
                if self.mode == "Active" and r["status"] not in activity.ACTIVE | {
                    "waiting"
                }:
                    continue
                if self.mode == "Delegates" and r["kind"] != "subagent":
                    continue
                title = ("↳  " if r["kind"] == "subagent" else "") + (
                    r["title"] or "Untitled"
                )
                add(
                    key,
                    (
                        title,
                        r["project"],
                        r["model"] or "—",
                        r["status"],
                        stamp(r["updated"]),
                    ),
                    r["status"],
                )
        if sel and self.grid.exists(sel[0]):
            self.grid.selection_set(sel[0])
        self.grid.yview_moveto(top)
        self.selection()

    def selected(self):
        sel = self.grid.selection()
        return self.rows.get(sel[0]) if sel and self.mode != "Health" else None

    def selection(self):
        r = self.selected()
        child = r and r["kind"] == "subagent"
        target = self.rows.get(r["parent"]) if child else r
        usable = bool(
            target
            and not self.busy
            and (
                not child
                or (
                    target["status"] in agent_health.LIVE
                    and r["status"] in agent_health.LIVE
                )
            )
        )
        self.submit.config(
            state="normal" if usable else "disabled",
            text="Steer via parent" if child else "Send instruction",
        )
        self.stop.config(
            state="normal" if usable and r["status"] in activity.ACTIVE else "disabled"
        )
        text = "Select a thread to send an instruction. Stop requests are cooperative."
        if r:
            text = (
                ("Via parent • " if child else "")
                + r["title"]
                + "    /    "
                + r["project"]
            )
        if self.mode == "Health":
            text = self.health_note
        if self.mode == "Models":
            text = "Latest run per unarchived thread. Counts include delegated agents."
        if self.mode == "Quality":
            text = "Latest 100 local checks. Counts exclude mutation tests."
        if self.mode == "Mutation runs":
            text = "Local Vitest reports. Errors include timeouts. A survivor needs review."
        self.note.config(text=text)

    def confirm(self, stop=False):
        item = self.selected()
        if not item or self.busy:
            return
        message = (
            "Stop work at the next safe point. Report what changed and any unfinished work."
            if stop
            else self.message.get("1.0", "end").strip()
        )
        if not message:
            self.status.config(text="Enter an instruction first.")
            return
        draft = self.message.get("1.0", "end").strip()
        target = item
        if item["kind"] == "subagent":
            target = self.rows.get(item["parent"])
            if (
                not target
                or target["status"] not in agent_health.LIVE
                or item["status"] not in agent_health.LIVE
            ):
                return
            message = f"For delegated task {item['id']} only, " + (
                "cancel it and report status."
                if stop
                else "relay this instruction if supported, otherwise report the limitation:\n"
                + message
            )
        if not messagebox.askokcancel(
            "Confirm instruction",
            f"Send to {target['project']} / {target['title']}?\n\n{message}\n\nThis can start a turn or answer a pending question. It does not forcibly interrupt a run.",
        ):
            return
        self.busy = True
        self.selection()
        self.status.config(text="Submitting to T3…")
        future = self.pool.submit(activity.send, target, message, self.db)

        def finish():
            if not future.done():
                self.root.after(100, finish)
                return
            self.busy = False
            error = future.exception()
            self.status.config(
                text=str(error)
                if error
                else "Instruction submitted. Check the thread for confirmation."
            )
            if (
                not error
                and not stop
                and self.message.get("1.0", "end").strip() == draft
            ):
                self.message.delete("1.0", "end")
            self.selection()

        finish()

    def close(self):
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.root.destroy()


if __name__ == "__main__":
    app = tk.Tk()
    Desk(app)
    app.mainloop()
