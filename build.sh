#!/usr/bin/env bash
# Rebuilds install.sh (single self-contained file) from install.template.sh + bot.py,
# and version.txt from BOT_VERSION in bot.py.
# The self-update address comes from update-url.txt (e.g. https://raw.githubusercontent.com/OWNER/REPO/main)
set -euo pipefail
cd "$(dirname "$0")"
# bot.py is made from the parts in src/ (in name order)
if [[ -d src ]]; then cat src/*.py > bot.py; fi
python3 - <<'PY'
import re
t = open("install.template.sh").read()
b = open("bot.py").read().rstrip("\n")
# the newest part of the changelog travels inside the bot: it posts it in Discord after an update
import json
v = re.search(r'^BOT_VERSION = "([\d.]+)"', b, re.M).group(1)
entries = re.split(r"(?m)^(?=## )", open("CHANGELOG.md").read())[1:]
assert entries[0].split("\n")[0].strip() == "## " + v, "CHANGELOG.md has no entry for v%s at the top" % v
log = ""
for e in entries:
    if log and len(log) + len(e) > 14000:
        break
    log += e
assert b.count('CHANGELOG = "__CHANGELOG__"') == 1
b = b.replace('CHANGELOG = "__CHANGELOG__"', "CHANGELOG = " + json.dumps(log, ensure_ascii=False))
open("bot.py", "w").write(b + "\n")
assert "__7DTD_BOT_PY__" not in b
assert t.count("\n__BOT_PY__\n") == 1
try:
    url = open("update-url.txt").read().strip().rstrip("/")
except FileNotFoundError:
    url = ""
t = t.replace('DEFAULT_UPDATE_URL="__UPDATE_URL__"', 'DEFAULT_UPDATE_URL="%s"' % url)
open("install.sh", "w").write(t.replace("\n__BOT_PY__\n", "\n" + b + "\n"))
v = re.search(r'^BOT_VERSION = "([\d.]+)"', b, re.M).group(1)
open("version.txt", "w").write(v + "\n")
print("built install.sh v%s%s" % (v, " (updates from %s)" % url if url else " (no update address yet)"))
PY
chmod +x install.sh
