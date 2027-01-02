"""Read-only inventory of the memory agents load: always, by catalog, or on demand."""

import json
import os
import posixpath
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import unquote

import memory

CATALOG = "MEMORY.md"


def entry(path, layer):
    item = dict(
        id=str(path), file=path.name, name=path.stem, layer=layer, about="", kind=""
    )
    item.update(text="", bytes=0, modified=None, links=[], problems=[])
    try:
        info = path.stat()
        item.update(
            text=path.read_text(encoding="utf-8-sig", errors="replace"),
            bytes=info.st_size,
            modified=info.st_mtime,
        )
    except FileNotFoundError:
        problem(item, "missing", "This file does not exist.")
    except OSError as exc:
        problem(item, "unreadable", f"Could not read it ({type(exc).__name__}).")
    return item


def problem(item, kind, text):
    item["problems"].append(dict(kind=kind, text=text))


def frontmatter(text):
    head = re.match(r"---\s*\n(.*?)\n---", text, re.S)
    fields = re.findall(
        r"^\s*(name|description|type):[ \t]*(\S.*?)\s*$", head[1] if head else "", re.M
    )
    return {k: v.strip("\"'").replace("\\\\", "\\") for k, v in fields}


def prose(text):
    return re.sub(r"```.*?```|`[^`\n]*`", "", text, flags=re.S)


def wikilinks(text):
    found = re.findall(r"\[\[([^\[\]|#]+)(?:[|#][^\]]*)?\]\]", prose(text))
    return dict.fromkeys(name.strip() for name in found)


def file_links(text):
    found = re.findall(r"\]\(<?([^()<>#]+\.md)\b", prose(text))
    return dict.fromkeys(
        posixpath.normpath(unquote(name)) for name in found if "://" not in name
    )


def claude_shelf(folder):
    files = [
        entry(p, "catalog" if p.name == CATALOG else "topic")
        for p in sorted(folder.glob("*.md"))
    ]
    topics = [f for f in files if f["layer"] == "topic"]
    names = {}
    for topic in topics:
        meta = frontmatter(topic["text"])
        topic.update(
            name=meta.get("name", topic["name"]),
            about=meta.get("description", ""),
            kind=meta.get("type", ""),
        )
        for name in (topic["name"], topic["file"], topic["file"][:-3]):
            names[name] = topic["id"]
    listed = set()
    for item in files:
        for name in wikilinks(item["text"]):
            if name in names:
                item["links"].append(names[name])
            else:
                problem(item, "broken", f"Links to [[{name}]], which no topic matches.")
        for name in file_links(item["text"]):
            if name in names:
                item["links"].append(names[name])
            elif item["layer"] == "catalog" and not (folder / name).is_file():
                problem(item, "dead", f"Lists {name}, which does not exist.")
        item["links"] = [x for x in dict.fromkeys(item["links"]) if x != item["id"]]
        if item["layer"] == "catalog":
            listed.update(item["links"])
    for topic in topics:
        if topic["id"] not in listed:
            problem(topic, "unlisted", f"Not listed in {CATALOG}, so it is easy to miss.")
    return files


def decision_shelf(root, store):
    files = []
    for path in sorted(store.glob("*.json")):
        if path.name == "lint-allow.json":
            continue
        item = entry(path, "decision")
        files.append(item)
        try:
            note = json.loads(item["text"])
            source, digest = note["source"], note["digest"]
            item.update(text=note["decision"], about=source, saved=note["date"])
        except (ValueError, KeyError, TypeError):
            problem(item, "unreadable", "This is not a valid decision note.")
            continue
        try:
            same = memory.evidence(root, source)[1] == digest
            reason = f"{source} changed since this was saved. The note may still be true."
        except (OSError, ValueError, TypeError):
            same, reason = False, f"{source} can't be read in {root}."
        if not same:
            problem(item, "stale", reason)
    return files


def repository(root):
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--path-format=absolute"]
            + ["--show-toplevel", "--git-common-dir"],
            cwd=root,
            capture_output=True,
            timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        top, common = result.stdout.decode().splitlines()
        return Path(top).resolve(), Path(common).resolve()
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def encoded(path):
    return re.sub("[^a-z0-9]", "-", str(path).lower())


def scan(projects, folder, claude=None, codex=None):
    """projects holds (title, path) pairs. folder is the installed workbench."""
    claude = claude or Path(os.getenv("CLAUDE_CONFIG_DIR", Path.home() / ".claude"))
    codex = codex or Path(os.getenv("CODEX_HOME", Path.home() / ".codex"))
    shared = [
        entry(claude / "CLAUDE.md", "always"),
        entry(codex / "AGENTS.md", "always"),
    ]
    if not any(f["problems"] for f in shared) and (
        Path(shared[0]["id"]).read_bytes() != Path(shared[1]["id"]).read_bytes()
    ):
        for item, other in zip(shared, ("AGENTS.md", "CLAUDE.md")):
            problem(item, "differs", f"Not identical to {other}. Agents get different rules.")

    shelves = {}
    places = {encoded(p): p for _, root in projects for p in root.parents}
    places[encoded(Path.home())] = Path.home()

    def shelf(key, name, path):
        if key not in shelves:
            files = [path / n for n in ("CLAUDE.md", "AGENTS.md")] if path else []
            shelves[key] = dict(
                name=name,
                path=str(path or ""),
                files=[entry(p, "project") for p in files if p.is_file()],
            )
        return shelves[key]["files"]

    for title, root in projects:
        shelf(encoded(root), title, root)
    for path in sorted(claude.glob("projects/*/memory")):
        key = path.parent.name.lower()
        place = places.get(key)
        name = str(place or path.parent.name)
        shelf(key, name, place).extend(claude_shelf(path))

    with ThreadPoolExecutor(8) as pool:
        found = list(pool.map(repository, [root for _, root in projects]))
    stores = {}
    for (_, root), repo in zip(projects, found):
        if repo and (repo[1] not in stores or repo[1].parent == repo[0]):
            stores[repo[1]] = root, repo[0]
    for common, (root, top) in stores.items():
        shelves[encoded(root)]["files"] += decision_shelf(top, common / "ai-workflow")

    return dict(
        shared=shared,
        shelves=sorted(shelves.values(), key=lambda s: -len(s["files"])),
        docs=[entry(p, "docs") for p in sorted(folder.glob("*.md"))],
    )
