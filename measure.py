import json
import pathlib
import re
import subprocess
import sys

p = subprocess.run(
    ["claude", "-p", "/context", "--no-session-persistence", "--output-format", "json"],
    capture_output=True,
    timeout=90,
)
r = json.loads(p.stdout)
assert not r["is_error"] and r["num_turns"] == 0
s = r["result"]
summary = s.split("### MCP Tools")[0].split("### MCP tools")[0][:1000]
m = re.search(r"### Memory files.*?(?=\n### |\Z)", s, re.I | re.S)
print(summary)
print(m[0][:1200] if m else [x for x in s.splitlines() if x.startswith("### ")][:20])
pathlib.Path(sys.argv[1]).write_text(s, encoding="utf8")
