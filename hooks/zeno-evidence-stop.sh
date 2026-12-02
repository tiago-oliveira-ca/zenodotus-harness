#!/usr/bin/env bash
# Zeno evidence — Stop hook (FEAT-runtime-enforcement).
#
# zeno-verify's rule "no done without evidence", enforced: in a repo with `.zeno/docs/`, when a
# card changed during this session (stories/, features/, tasks/; not archive/) says Status testing
# or closed but its `## Proof` has no evidence record (`### E-…` with a `- Result:` line, see
# zeno/references/evidence-contract.md), the stop is blocked once with the cards named.
#
# Each card version (path + modification time) blocks at most once per session — the state lives in
# ~/.claude/metrics/evidence-stop/<session>.json — so an unresolved card does not nag every turn;
# editing the card again re-arms it. It never blocks twice in a row (`stop_hook_active`), never
# outside a zeno repo, and fails open:
# any error, missing Python, or unreadable payload lets the session stop. "This session" starts at
# the transcript's first timestamp; without one, the last 12 hours.

PY=""
for _c in python3 python; do
  if command -v "$_c" >/dev/null 2>&1 && "$_c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' >/dev/null 2>&1; then PY="$_c"; break; fi
done
[ -z "$PY" ] && exit 0

IFS= read -r -d '' SCRIPT <<'PY'
import json
import os
import re
import stat
import sys
import time
from datetime import datetime

KINDS = {"stories": "STORY", "features": "FEAT", "tasks": "TASK"}
STATUS = re.compile(r"^\*\*Status:\*\*\s*(\w+)", re.MULTILINE)
RECORD = re.compile(r"###\s+E-[\w.-]+\s*")
RESULT = re.compile(r"- Result:\s*(?:pass|fail|blocked|not_run|not_applicable)\s*")


def session_start(transcript):
    try:
        with open(transcript, encoding="utf-8") as handle:
            for line in handle:
                stamp = json.loads(line).get("timestamp")
                if stamp:
                    return datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
    except Exception:
        pass
    return time.time() - 12 * 3600


def plain_directory(path):
    try:
        info = os.lstat(path)
        return stat.S_ISDIR(info.st_mode) and not (
            getattr(info, "st_file_attributes", 0)
            & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
        )
    except OSError:
        return False


def zeno_root(cwd):
    path = os.path.abspath(cwd)
    while True:
        if all(plain_directory(os.path.join(path, *parts))
               for parts in ((".zeno",), (".zeno", "docs"))):
            return path
        # Worktrees and submodules have a .git file instead of a directory.
        if os.path.lexists(os.path.join(path, ".git")):
            return None
        parent = os.path.dirname(path)
        if parent == path:
            return None
        path = parent


def has_evidence(text):
    in_proof = False
    in_record = False
    fence = ""
    for line in text.splitlines():
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
        if fence:
            if (marker and marker[1].startswith(fence) and not marker[2].strip()):
                fence = ""
            continue
        if marker:
            fence = marker[1]
            continue
        if line.startswith("## "):
            in_proof = line.rstrip() == "## Proof"
            in_record = False
        elif line.startswith("#"):
            in_record = in_proof and RECORD.fullmatch(line) is not None
        elif in_record and RESULT.fullmatch(line):
            return True
    return False


def read_recent_card(entry, since):
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        if not entry.is_file(follow_symlinks=False):
            return None
        fd = os.open(entry.path, flags)
        with os.fdopen(fd, encoding="utf-8") as handle:
            details = os.fstat(handle.fileno())
            if stat.S_ISREG(details.st_mode) and details.st_mtime >= since:
                return handle.read()
    except (OSError, UnicodeError):
        return None
    return None


def seen_path(session):
    name = re.sub(r"[^A-Za-z0-9_-]", "_", str(session or "unknown"))[:80]
    folder = os.path.join((os.environ.get("HOME") or os.path.expanduser("~")), ".claude", "metrics", "evidence-stop")
    return folder, os.path.join(folder, name + ".json")


def load_seen(path):
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_seen(folder, path, seen):
    try:
        os.makedirs(folder, exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(seen, handle)
        os.replace(tmp, path)
        cutoff = time.time() - 7 * 86400  # forget sessions older than a week
        for name in os.listdir(folder):
            old = os.path.join(folder, name)
            if os.path.getmtime(old) < cutoff:
                os.remove(old)
    except OSError:
        pass


def main():
    payload = json.loads(sys.stdin.read())
    if not isinstance(payload, dict) or payload.get("stop_hook_active"):
        return
    root = zeno_root(payload.get("cwd") or os.getcwd())
    if not root:
        return
    since = session_start(payload.get("transcript_path") or "")
    state_dir, state = seen_path(payload.get("session_id"))
    seen = load_seen(state)
    missing = []
    for kind, prefix in KINDS.items():
        folder = os.path.join(root, ".zeno", "docs", kind)
        if not plain_directory(folder):
            continue
        try:
            with os.scandir(folder) as entries:
                cards = sorted(entries, key=lambda entry: entry.name)
        except OSError:
            continue
        for entry in cards:
            if not re.fullmatch(rf"{prefix}-[A-Za-z0-9][A-Za-z0-9._-]*\.md", entry.name):
                continue
            text = read_recent_card(entry, since)
            if text is None:
                continue
            status = STATUS.search(text)
            if status and status.group(1).lower() in ("testing", "closed") and not has_evidence(text):
                try:
                    version = str(entry.stat(follow_symlinks=False).st_mtime_ns)
                except OSError:
                    continue
                if seen.get(entry.path) == version:
                    continue
                seen[entry.path] = version
                missing.append(f"{kind}/{entry.name[:-3]} ({status.group(1)})")
    if missing:
        save_seen(state_dir, state, seen)
        print(json.dumps({
            "decision": "block",
            "reason": "zeno-evidence: these cards changed this session claim testing/closed but "
            "their ## Proof has no evidence record (### E-… with a - Result: line; see "
            "zeno/references/evidence-contract.md): " + ", ".join(missing)
            + ". Record the evidence, or set the Status back, before finishing.",
        }))


try:
    main()
except Exception:
    pass
PY

"$PY" -c "$SCRIPT" 2>/dev/null
exit 0
