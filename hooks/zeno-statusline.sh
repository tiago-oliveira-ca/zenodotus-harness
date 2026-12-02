#!/usr/bin/env bash
# Zeno status line — opt-in Claude Code status line (FEAT-runtime-enforcement).
#
# Prints one line: model | session cost | context used | this session's Bash failures (from
# zeno-failure-tracker.sh's state, ~/.claude/metrics/failures/<session>.json), e.g.
#   Sonnet 5.5 | $1.23 | ctx 43% | fails 4 (max x3)
# install.sh wires it only with ZENO_STATUSLINE=1 and when no statusLine is set. Never fails: on
# missing fields or bad input it prints what it can.

PY=""
for _c in python3 python; do
  if command -v "$_c" >/dev/null 2>&1 && "$_c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' >/dev/null 2>&1; then PY="$_c"; break; fi
done
if [ -z "$PY" ]; then echo "zeno"; exit 0; fi

IFS= read -r -d '' SCRIPT <<'PY'
import json, os, re, sys

try:
    sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles default to a legacy code page
except Exception:
    pass
try:
    data = json.loads(sys.stdin.read())
    if not isinstance(data, dict):
        data = {}
except Exception:
    data = {}


def get(*keys):
    value = data
    for key in keys:
        value = value.get(key) if isinstance(value, dict) else None
    return value


parts = [str(get("model", "display_name") or get("model", "id") or "zeno")]
cost = get("cost", "total_cost_usd")
if isinstance(cost, (int, float)):
    parts.append(f"${cost:.2f}")
used = get("context_window", "used_percentage")
if isinstance(used, (int, float)):
    parts.append(f"ctx {used:.0f}%")
session = re.sub(r"[^A-Za-z0-9_-]", "_", str(get("session_id") or ""))[:80]
if session:
    path = os.path.join((os.environ.get("HOME") or os.path.expanduser("~")), ".claude", "metrics", "failures", session + ".json")
    try:
        counts = [v for v in json.load(open(path, encoding="utf-8")).values() if isinstance(v, int)]
        if counts:
            parts.append(f"fails {sum(counts)} (max x{max(counts)})")
    except (OSError, ValueError, AttributeError):
        pass
print(" | ".join(parts))
PY

printf '%s' "$(cat 2>/dev/null)" | "$PY" -c "$SCRIPT" 2>/dev/null || echo "zeno"
exit 0
