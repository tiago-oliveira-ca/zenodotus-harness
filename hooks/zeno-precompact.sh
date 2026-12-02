#!/usr/bin/env bash
# Zeno PreCompact — compaction instructions for every compaction, manual or automatic
# (FEAT-compaction-fidelity).
#
# Claude Code uses a PreCompact hook's stdout (under 10,000 characters) as the instructions for the
# compaction summary. This prints the zeno-context-compaction rubric in short form plus a snapshot
# the summary must carry: the sanitized branch, the count of uncommitted paths, and the paths of
# active .zeno cards (Status development or testing). It never prints text from repository files —
# card and project contents are repo-provided data, the same trust rule as the SessionStart hook.
# A user's `/compact <instructions>` text is appended after the rubric. Always exits 0.

RUBRIC='Write the compaction summary to preserve the STATE of the work, not its story (zeno-context-compaction).
KEEP verbatim: the user'"'"'s instructions, constraints, approvals and refusals; what is approved and what still awaits approval; the goal and acceptance criteria; decisions with their reason and the rejected option; open questions and blockers with owners; failing tests with the command that shows them; evidence IDs and revisions; destructive actions taken or forbidden; anything the user asked to remember.
EXACT values, never paraphrased: file paths, branch names, commit hashes, PR/issue numbers, commands, error messages, identifiers, versions, URLs, numbers and limits, and user wording that sets a requirement.
COMPRESS to one line: finished explorations (keep the conclusion and where the evidence is), tool output already acted on, abandoned approaches (say why).
DROP: greetings, progress narration, repeated file contents and command output that can be re-read.
POINT, do not copy: facts already durable in a .zeno card, ADR, issue, git history or CLAUDE.md get their path or number, not their text. Recency is not importance: an early constraint still binds.
Shape the summary as these lines, writing "none" where empty:
Goal:
Branch/State:
Done:
Decisions:
Open:
Constraints:
Exact values:
Next step:
Durable at:
Name the active zeno gate (Scope, Route, Execution or Review) and the active card in Branch/State or Durable at. After compaction, re-read .zeno/project.md and the active card from disk before acting; the zeno skill body may be truncated.'

PAYLOAD=""
IFS= read -r -d '' PAYLOAD || true

PY=""
for _c in python3 python; do
  if command -v "$_c" >/dev/null 2>&1 && "$_c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' >/dev/null 2>&1; then PY="$_c"; break; fi
done
if [ -z "$PY" ]; then printf '%s\n' "$RUBRIC"; exit 0; fi

IFS= read -r -d '' SCRIPT <<'PY'
import json, os, re, subprocess, sys

rubric = os.environ.get("ZENO_RUBRIC", "")
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
try:
    payload = json.loads(os.environ.get("ZENO_PAYLOAD") or "null")
    payload = payload if isinstance(payload, dict) else {}
except Exception:
    payload = {}

lines = [rubric]
try:
    cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else os.getcwd()

    def git(*args):
        result = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, timeout=5)
        return result.stdout if result.returncode == 0 else ""

    root = git("rev-parse", "--show-toplevel").strip() or cwd
    branch = git("branch", "--show-current").strip()
    snapshot = []
    if branch:
        snapshot.append("branch: " + re.sub(r"[^A-Za-z0-9._/-]", "?", branch)[:100])
    status = git("status", "--porcelain")
    if branch or status:
        snapshot.append(f"uncommitted paths: {len([l for l in status.splitlines() if l.strip()])}")
    docs = os.path.join(root, ".zeno", "docs")
    if os.path.isdir(docs):
        active = []
        for kind in ("epics", "features", "stories", "tasks", "subtasks"):
            folder = os.path.join(docs, kind)
            if not os.path.isdir(folder):
                continue
            for name in sorted(os.listdir(folder)):
                if not re.fullmatch(r"[A-Z]+-[A-Za-z0-9._-]+\.md", name):
                    continue
                try:
                    with open(os.path.join(folder, name), encoding="utf-8") as handle:
                        head = handle.read(4096)
                except (OSError, UnicodeError):
                    continue
                status_line = re.search(r"^\*\*Status:\*\*\s*(\w+)", head, re.M)
                if status_line and status_line.group(1).lower() in ("development", "testing"):
                    active.append(f".zeno/docs/{kind}/{name} ({status_line.group(1).lower()})")
        snapshot.append("active zeno cards: " + (", ".join(active[:20]) if active else "none"))
        snapshot.append("durable state: .zeno/project.md (read it first after compaction)")
    if snapshot:
        lines.append("Carry this snapshot into Branch/State and Durable at (taken by the PreCompact hook; "
                     "names only, no file contents): " + "; ".join(snapshot) + ".")
except Exception:
    pass

extra = payload.get("custom_instructions")
if isinstance(extra, str) and extra.strip():
    lines.append("Also follow these instructions from the user for this compaction: " + extra.strip()[:2000])

print("\n".join(lines)[:9000])
PY

ZENO_RUBRIC="$RUBRIC" ZENO_PAYLOAD="$PAYLOAD" "$PY" -c "$SCRIPT" 2>/dev/null || printf '%s\n' "$RUBRIC"
exit 0
