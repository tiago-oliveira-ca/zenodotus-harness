#!/usr/bin/env bash
# End-to-end test of install.sh for both targets, in a scratch home. Works on macOS, Linux and Git Bash.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TEST_ROOT="$(mktemp -d)"
trap 'rm -rf "$TEST_ROOT"' EXIT
export HOME="$TEST_ROOT/home"
export CLAUDE_HOME="$TEST_ROOT/claude config"
export CODEX_HOME="$TEST_ROOT/codex"
export ZENO_AGENTS_SKILLS_DIR="$HOME/.agents/skills"   # required with a custom CODEX_HOME
mkdir -p "$HOME"
export PYTHONUTF8=1

fail() { echo "FAIL: $*" >&2; exit 1; }

# --- help and argument validation ---
bash "$REPO_ROOT/install.sh" --help | grep -q -- "--target" || fail "--help missing usage"
if bash "$REPO_ROOT/install.sh" --target bogus >/dev/null 2>&1; then fail "--target bogus should fail"; fi
if bash "$REPO_ROOT/install.sh" --nope >/dev/null 2>&1; then fail "unknown flag should fail"; fi
test ! -e "$CLAUDE_HOME" || fail "invalid invocations must not install anything"

# --- default target is claude only ---
bash "$REPO_ROOT/install.sh" >/dev/null
test -f "$CLAUDE_HOME/CLAUDE.md" || fail "claude: CLAUDE.md missing"
test -f "$CLAUDE_HOME/skills/zeno/SKILL.md" || fail "claude: zeno skill missing"
test -f "$CLAUDE_HOME/hooks/zeno-session-start.sh" || fail "claude: session hook missing"
test -x "$CLAUDE_HOME/hooks/zeno-advisor-guard.sh" || fail "claude: advisor guard hook missing or not executable"
test -x "$CLAUDE_HOME/hooks/zeno-enforce.sh" || fail "claude: enforce hook missing or not executable"
test -x "$CLAUDE_HOME/hooks/zeno-evidence-stop.sh" || fail "claude: evidence stop hook missing or not executable"
test -x "$CLAUDE_HOME/hooks/zeno-failure-tracker.sh" || fail "claude: failure tracker missing or not executable"
test -x "$CLAUDE_HOME/hooks/zeno-statusline.sh" || fail "claude: status line script missing or not executable"
test -x "$CLAUDE_HOME/hooks/zeno-precompact.sh" || fail "claude: precompact hook missing or not executable"
test ! -e "$CODEX_HOME" || fail "default target must not touch CODEX_HOME"

# --- codex target ---
bash "$REPO_ROOT/install.sh" --target codex >/dev/null
test -f "$CODEX_HOME/AGENTS.md" || fail "codex: AGENTS.md missing"
test -f "$HOME/.agents/skills/zeno/SKILL.md" || fail "codex: zeno skill missing from ~/.agents/skills"
test ! -e "$CODEX_HOME/skills/zeno" || fail "codex: managed skills must not land in CODEX_HOME/skills"
test -f "$CODEX_HOME/hooks/zeno-session-start.sh" || fail "codex: session hook missing"
grep -q '^compact_prompt = ' "$CODEX_HOME/config.toml" || fail "codex: compaction prompt missing"

# --- a CODEX_HOME that could break out of the hook command's quotes is refused before anything is written ---
# ($ and a backtick are valid in Windows file names; a double quote is not, so that case is Unix-only.)
BAD_HOMES=("$TEST_ROOT"'/we$ird' "$TEST_ROOT"'/we`ird')
case "$(uname -s)" in MINGW*|MSYS*|CYGWIN*) ;; *) BAD_HOMES+=("$TEST_ROOT"'/we"ird') ;; esac
for BAD_HOME in "${BAD_HOMES[@]}"; do
  if CODEX_HOME="$BAD_HOME" bash "$REPO_ROOT/install.sh" --target codex >/dev/null 2>&1; then fail "unsafe CODEX_HOME should be refused: $BAD_HOME"; fi
  test ! -e "$BAD_HOME" || fail "unsafe CODEX_HOME must not create anything: $BAD_HOME"
done

# --- a user's own hooks and permission rules survive, and ours are added once ---
PYSEED=python3
command -v python3 >/dev/null 2>&1 && python3 -c 'import sys' >/dev/null 2>&1 || PYSEED=python
"$PYSEED" - "$CLAUDE_HOME/settings.json" <<'SEED'
import json, sys
path = sys.argv[1]
data = json.load(open(path, encoding="utf-8"))
data["hooks"].setdefault("PreToolUse", []).append({"hooks": [{"type": "command", "command": "/home/u/.config/iterm2/cc-status"}]})
data["permissions"] = {"allow": ["Bash(ls:*)"], "deny": ["Read(.env)", "Bash(curl:*)"]}
data["model"] = "opus"  # the user's choice: never changed, and no advisorModel added
json.dump(data, open(path, "w", encoding="utf-8"), indent=2)
SEED

# A wrapper and a different matcher must survive without suppressing registration.
"$PYSEED" - "$CLAUDE_HOME/settings.json" <<'SEED'
import json, sys
path = sys.argv[1]
data = json.load(open(path, encoding="utf-8"))
entries = data["hooks"]["PreToolUse"]
managed = next(entry for entry in entries if entry.get("matcher") == "Bash")
managed["matcher"] = "Read"
entries.append({"matcher": "Bash", "hooks": [
    {"type": "command", "command": "bash ~/bin/my-zeno-enforce.sh"},
]})
json.dump(data, open(path, "w", encoding="utf-8"), indent=2)
SEED

# --- all targets, twice: idempotent, hooks registered exactly once ---
bash "$REPO_ROOT/install.sh" --target all >/dev/null
bash "$REPO_ROOT/install.sh" --target all >/dev/null

PYBIN=python3
command -v python3 >/dev/null 2>&1 && python3 -c 'import sys' >/dev/null 2>&1 || PYBIN=python

# --- a duplicated Zenodotus hook registration is collapsed to one on the next install ---
"$PYBIN" - "$CLAUDE_HOME/settings.json" <<'DUP'
import json, sys
path = sys.argv[1]
data = json.load(open(path, encoding="utf-8"))
ours = data["hooks"]["SessionStart"][0]
data["hooks"]["SessionStart"].append(ours)  # an exact duplicate: collapsed
# lookalikes the user owns: kept
data["hooks"]["SessionStart"].append({"hooks": [{"type": "command", "command": "bash ~/bin/my-zeno-session-start.sh"}]})
mixed = {k: v for k, v in ours.items() if k != "hooks"}  # same matcher as ours
mixed["hooks"] = [{"type": "command", "command": ours["hooks"][0]["command"]},
                  {"type": "command", "command": "echo user-hook-in-mixed-entry"}]
data["hooks"]["SessionStart"].append(mixed)
data["hooks"]["SessionStart"].append({"matcher": "resume", "hooks": [{"type": "command", "command": ours["hooks"][0]["command"]}]})
json.dump(data, open(path, "w", encoding="utf-8"), indent=2)
DUP
bash "$REPO_ROOT/install.sh" >/dev/null
"$PYBIN" - "$CLAUDE_HOME/settings.json" <<'ONE' || fail "claude: duplicate SessionStart registration not collapsed"
import json, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
entries = data["hooks"]["SessionStart"]
cmds = [h["command"] for e in entries for h in e.get("hooks", [])]
ours = [c for c in cmds if c.endswith('/.claude/hooks/zeno-session-start.sh"')]
default = [c for e in entries if e.get("matcher") != "resume" for h in e["hooks"] for c in [h["command"]]
           if c.endswith('/.claude/hooks/zeno-session-start.sh"')]
assert len(default) == 1, cmds                       # duplicate under the same matcher collapsed
assert any(e.get("matcher") == "resume" for e in entries), entries  # different matcher kept
assert "bash ~/bin/my-zeno-session-start.sh" in cmds, cmds          # user's wrapper kept
assert "echo user-hook-in-mixed-entry" in cmds, cmds                 # user hook in a mixed entry kept
assert cmds.index(default[0]) == 0, cmds                             # first one wins
ONE
# remove the test-only lookalikes so the checks below see an ordinary install
"$PYBIN" - "$CLAUDE_HOME/settings.json" <<'CLEAN'
import json, sys
path = sys.argv[1]
data = json.load(open(path, encoding="utf-8"))
data["hooks"]["SessionStart"] = data["hooks"]["SessionStart"][:1]
json.dump(data, open(path, "w", encoding="utf-8"), indent=2)
CLEAN

# The bash running this test, as a path Python can launch: on Windows a bare `bash` from Python
# resolves to System32's WSL bash, not Git Bash.
TEST_BASH="$BASH"
command -v cygpath >/dev/null 2>&1 && TEST_BASH="$(cygpath -w "$BASH")"
export TEST_BASH
"$PYBIN" - "$CLAUDE_HOME/settings.json" "$CODEX_HOME/hooks.json" <<'PY'
import json, os, shlex, subprocess, sys, tempfile
from pathlib import Path
claude, codex = (json.load(open(p))["hooks"] for p in sys.argv[1:3])
def count(entries, marker):
    return sum(marker in h.get("command", "") for e in entries for h in e.get("hooks", []))
assert count(claude["SessionStart"], "zeno-session-start.sh") == 1, "claude SessionStart not exactly once"
assert count(claude["Stop"], "zeno-cost-tracker.sh") == 1, "claude Stop not exactly once"
assert count(codex["SessionStart"], "zeno-session-start.sh") == 1, "codex SessionStart not exactly once"
managed_path = Path(sys.argv[1]).resolve().parent / "hooks/zeno-enforce.sh"
assert [e.get("matcher") for e in claude["PreToolUse"] for h in e["hooks"]
        if Path(shlex.split(h["command"])[-1]) == managed_path] == ["Read", "Bash"]
assert count(claude["PreToolUse"], "my-zeno-enforce.sh") == 1
assert count(claude["Stop"], "zeno-evidence-stop.sh") == 1, "claude Stop evidence not exactly once"
assert count(claude["PreCompact"], "zeno-precompact.sh") == 1, "claude PreCompact rubric not exactly once"
assert "PreCompact" not in codex, "the compaction rubric hook is Claude Code only"
for event in ("PostToolUse", "PostToolUseFailure"):
    assert count(claude[event], "zeno-failure-tracker.sh") == 1, f"claude {event} failure tracker not exactly once"
    assert [e.get("matcher") for e in claude[event] if count([e], "zeno-failure-tracker.sh")] == ["Bash"], event
def run_installed(event, script, payload):
    command = next(h["command"] for e in claude[event] for h in e["hooks"] if e.get("matcher") in (None, "Bash") and Path(shlex.split(h["command"])[-1]) == Path(sys.argv[1]).resolve().parent / "hooks" / script)
    assert Path(shlex.split(command)[1]) == Path(sys.argv[1]).resolve().parent / "hooks" / script, command
    return subprocess.run([os.environ["TEST_BASH"], "-c", command], input=json.dumps(payload), text=True, capture_output=True)

pre_tool = run_installed("PreToolUse", "zeno-enforce.sh", {"tool_name": "Bash", "tool_input": {"command": "cat .env"}})
assert pre_tool.returncode == 2 and "zeno-enforce" in pre_tool.stderr, pre_tool
with tempfile.TemporaryDirectory() as scratch:
    card = Path(scratch) / ".zeno/docs/stories/STORY-install.md"
    card.parent.mkdir(parents=True)
    card.write_text("**Status:** testing\n\n## Proof\n", encoding="utf-8")
    payload = {"cwd": scratch, "stop_hook_active": False}
    stop = run_installed("Stop", "zeno-evidence-stop.sh", payload)
    assert stop.returncode == 0 and json.loads(stop.stdout)["decision"] == "block", stop
    payload["stop_hook_active"] = True
    retry = run_installed("Stop", "zeno-evidence-stop.sh", payload)
    assert retry.returncode == 0 and retry.stdout == "", retry
assert count(claude["PreToolUse"], "iterm2/cc-status") == 1, "user's own PreToolUse hook lost"
assert "PreToolUse" not in codex, "enforcement hooks are Claude Code only"
perms = json.load(open(sys.argv[1]))["permissions"]
assert perms["allow"] == ["Bash(ls:*)"], perms
settings = json.load(open(sys.argv[1]))
assert settings.get("model") == "opus" and "advisorModel" not in settings, "installer must not set the model"
assert "statusLine" not in settings, "status line is opt-in (ZENO_STATUSLINE=1)"
assert "Bash(curl:*)" in perms["deny"], "user's deny rule lost"
for rule in ("Read(**/.env)", "Read(**/.env.local)", "Read(**/.env.production)", "Read(**/*.pem)", "Read(**/*.key)", "Read(**/id_rsa)",
             "Read(~/.aws/credentials)", "Read(**/.npmrc)", "Read(**/.kube/config)",
             "Read(**/.docker/config.json)", "Read(**/credentials.json)", "Read(**/secrets.json)",
             "Read(**/id_rsa)", "Read(**/id_ed25519)", "Read(**/id_ecdsa)"):
    assert perms["deny"].count(rule) == 1, (rule, perms["deny"])
assert len(perms["deny"]) == len(set(perms["deny"])), "duplicate deny rules"
assert not [r for r in perms["deny"] if r == "Read(**/.env.*)"], "template .env files must stay readable"
assert "Read(~/.ssh/**)" not in perms["deny"], "ssh config and known_hosts stay readable"
assert "Read(~/.ssh/id_*)" not in perms["deny"], "public keys stay readable"
import glob, os
leftovers = glob.glob(os.path.join(os.path.dirname(sys.argv[1]), ".zeno-tmp-*")) + glob.glob(os.path.join(os.path.dirname(sys.argv[2]), ".zeno-tmp-*"))
assert not leftovers, f"temp files left behind: {leftovers}"
print("hooks registered exactly once")
PY

# --- ZENO_STATUSLINE=1 wires the status line once, and never replaces one the user set ---
ZENO_STATUSLINE=1 bash "$REPO_ROOT/install.sh" >/dev/null
ZENO_STATUSLINE=1 bash "$REPO_ROOT/install.sh" >/dev/null
"$PYBIN" - "$CLAUDE_HOME/settings.json" <<'SL' || fail "claude: opt-in status line not wired"
import json, sys
line = json.load(open(sys.argv[1], encoding="utf-8"))["statusLine"]
assert line["type"] == "command" and "zeno-statusline.sh" in line["command"], line
SL
"$PYBIN" - "$CLAUDE_HOME/settings.json" <<'MINE'
import json, sys
path = sys.argv[1]
data = json.load(open(path, encoding="utf-8"))
data["statusLine"] = {"type": "command", "command": "~/my-line.sh"}
json.dump(data, open(path, "w", encoding="utf-8"), indent=2)
MINE
ZENO_STATUSLINE=1 bash "$REPO_ROOT/install.sh" >/dev/null
"$PYBIN" -c 'import json,sys; assert json.load(open(sys.argv[1]))["statusLine"]["command"] == "~/my-line.sh"' "$CLAUDE_HOME/settings.json" \
  || fail "claude: install replaced the user's status line"

# --- the installed SessionStart hook runs and emits valid JSON ---
(cd "$TEST_ROOT" && bash "$CLAUDE_HOME/hooks/zeno-session-start.sh" </dev/null | "$PYBIN" -c 'import json,sys; json.load(sys.stdin)') \
  || fail "installed session hook did not emit valid JSON"

# Both invocations address the same default installation.
(unset CLAUDE_HOME; bash "$REPO_ROOT/install.sh" >/dev/null)
CLAUDE_HOME="$HOME/.claude" bash "$REPO_ROOT/install.sh" >/dev/null
"$PYBIN" - "$HOME/.claude/settings.json" <<'DEFAULT'
import json, sys
with open(sys.argv[1], encoding="utf-8") as stream:
    hooks = json.load(stream)["hooks"]
for event, script in (("PreToolUse", "zeno-enforce.sh"), ("Stop", "zeno-evidence-stop.sh")):
    count = sum(script in hook.get("command", "") for entry in hooks[event]
                for hook in entry["hooks"])
    assert count == 1, (event, script, count)
DEFAULT

echo "install.sh test passed"
