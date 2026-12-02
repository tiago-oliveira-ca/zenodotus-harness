#!/usr/bin/env bash
# Zeno failure tracker — PostToolUse + PostToolUseFailure hook on Bash (FEAT-runtime-enforcement).
#
# zeno-debug's "three failed fixes → stop patching" rule, counted instead of remembered:
#   - A failing Bash call (PostToolUseFailure; its `error` starts with `Exit code N`) is fingerprinted
#     as the command's program name + the first real error line with paths and numbers masked, and
#     counted per session in ~/.claude/metrics/failures/<session>.json.
#   - On the 3rd identical failure (and every 3rd after) it adds context telling the model to stop
#     patching, run zeno-debug phase 1, and consult the advisor if one is configured.
#   - Every Bash call appends one line to ~/.claude/metrics/events.jsonl: time, session, cwd, program
#     name, failed, exit code, fingerprint. Never the arguments or the output — they can hold secrets.
# It never blocks and always exits 0; state files older than 7 days are pruned.

PY=""
for _c in python3 python; do
  if command -v "$_c" >/dev/null 2>&1 && "$_c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' >/dev/null 2>&1; then PY="$_c"; break; fi
done
[ -z "$PY" ] && exit 0

IFS= read -r -d '' SCRIPT <<'PY'
import hashlib, json, os, re, shlex, sys, time

WRAPPERS = {"sudo", "command", "env", "time", "nice", "nohup", "timeout", "exec", "builtin", "xargs"}
EVERY = 3


def program(command):
    try:
        words = shlex.split(command)
    except ValueError:
        words = command.split()
    while words and (words[0] in WRAPPERS or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0])
                     or words[0].startswith("-") or re.fullmatch(r"\d+[smhd]?", words[0])):
        words.pop(0)
    return re.sub(r"[^A-Za-z0-9._+-]", "", (words[0].replace("\\", "/").rsplit("/", 1)[-1] if words else ""))[:40] or "?"


def error_key(error):
    lines = [line.strip() for line in str(error).splitlines() if line.strip()]
    lines = [line for line in lines if not re.match(r"^Exit code -?\d+$", line)] or lines or [""]
    key = re.sub(r"(?:[A-Za-z]:)?[\\/][^\s:'\"]+", "PATH", lines[0])
    return re.sub(r"\d+", "N", key)[:300]


def exit_code(error):
    match = re.match(r"\s*Exit code (-?\d+)", str(error))
    return int(match.group(1)) if match else None


def metrics_dir(*parts):
    return os.path.join((os.environ.get("HOME") or os.path.expanduser("~")), ".claude", "metrics", *parts)


def main():
    payload = json.loads(sys.stdin.read())
    if not isinstance(payload, dict) or payload.get("tool_name") != "Bash":
        return
    event = payload.get("hook_event_name")
    if event not in ("PostToolUse", "PostToolUseFailure"):
        return
    command = str((payload.get("tool_input") or {}).get("command") or "")
    session = re.sub(r"[^A-Za-z0-9_-]", "_", str(payload.get("session_id") or "unknown"))[:80]
    head = program(command)
    failed = event == "PostToolUseFailure"
    fingerprint = None
    escalate = None
    if failed:
        error = payload.get("error") or ""
        fingerprint = hashlib.sha1(f"{head}\n{error_key(error)}".encode("utf-8")).hexdigest()[:12]
        folder = metrics_dir("failures")
        state = os.path.join(folder, session + ".json")
        try:
            os.makedirs(folder, exist_ok=True)
            try:
                counts = json.load(open(state, encoding="utf-8"))
                counts = counts if isinstance(counts, dict) else {}
            except (OSError, ValueError):
                counts = {}
            counts[fingerprint] = int(counts.get(fingerprint, 0)) + 1
            tmp = state + ".tmp"
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump(counts, handle)
            os.replace(tmp, state)
            cutoff = time.time() - 7 * 86400
            for name in os.listdir(folder):
                old = os.path.join(folder, name)
                if os.path.getmtime(old) < cutoff:
                    os.remove(old)
            if counts[fingerprint] % EVERY == 0:
                escalate = counts[fingerprint]
        except OSError:
            pass
    try:
        os.makedirs(metrics_dir(), exist_ok=True)
        with open(metrics_dir("events.jsonl"), "a", encoding="utf-8") as log:
            log.write(json.dumps({
                "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "session": session,
                "cwd": str(payload.get("cwd") or ""),
                "head": head,
                "failed": failed,
                "exit": exit_code(payload.get("error")) if failed else 0,
                "fingerprint": fingerprint,
            }) + "\n")
    except OSError:
        pass
    if escalate:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PostToolUseFailure",
            "additionalContext": (
                f"zeno-failure-tracker: this `{head}` failure has now happened {escalate} times "
                "this session with the same error. Stop patching. Run zeno-debug phase 1 (read the "
                "real error, reproduce it, trace the data flow back to the cause) before the next "
                "change, and consult the advisor if one is configured. If each fix exposes a new "
                "failure, question the design instead."
            ),
        }}))


try:
    main()
except Exception:
    pass
PY

printf '%s' "$(cat 2>/dev/null)" | "$PY" -c "$SCRIPT" 2>/dev/null
exit 0
