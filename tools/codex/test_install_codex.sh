#!/usr/bin/env bash
# End-to-end regression test for ownership-bounded Codex installation.

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TEST_ROOT="$(mktemp -d)"
trap 'rm -rf "$TEST_ROOT"' EXIT
TEST_HOME="$TEST_ROOT/codex"
# Skills now install into the agents skills dir; a scratch HOME as well as the explicit override
# means no test run can reach the real ~/.agents.
export HOME="$TEST_ROOT/home"
export ZENO_AGENTS_SKILLS_DIR="$TEST_ROOT/agents/skills"
AGENTS="$ZENO_AGENTS_SKILLS_DIR"

# Legacy layout: an earlier install put managed skills in $CODEX_HOME/skills.
mkdir -p \
  "$HOME" \
  "$TEST_HOME/skills/.system" \
  "$TEST_HOME/skills/user-skill" \
  "$TEST_HOME/skills/obsolete-skill" \
  "$TEST_HOME/skills/zeno/references" \
  "$TEST_HOME/hooks" \
  "$AGENTS/foreign-skill" \
  "$AGENTS/zeno/references"

printf 'codex-owned\n' > "$TEST_HOME/skills/.system/keep.txt"
printf 'user-owned\n' > "$TEST_HOME/skills/user-skill/keep.txt"
printf 'obsolete\n' > "$TEST_HOME/skills/obsolete-skill/stale.txt"
printf 'stale nested content\n' > "$TEST_HOME/skills/zeno/references/stale.md"
printf 'zeno\nobsolete-skill\n' > "$TEST_HOME/.zenodotus-managed-skills"
printf '#!/usr/bin/env bash\n' > "$TEST_HOME/hooks/zeno-cost-tracker.sh"
printf 'foreign\n' > "$AGENTS/foreign-skill/keep.txt"
printf 'stale export\n' > "$AGENTS/zeno/references/stale-export.md"

cat > "$TEST_HOME/hooks.json" <<JSON
{
  "hooks": {
    "SessionStart": [
      {"hooks": [{"type": "command", "command": "bash \"$TEST_HOME/hooks/zeno-session-start.sh\""}]},
      {"hooks": [{"type": "command", "command": "bash '$TEST_HOME/hooks/zeno-session-start.sh'"}]},
      {"hooks": [{"type": "command", "command": "bash \"$TEST_HOME/bin/my-zeno-session-start.sh\""}]}
    ],
    "Stop": [
      {"hooks": [{"type": "command", "command": "bash \"$TEST_HOME/hooks/zeno-cost-tracker.sh\""}]},
      {"hooks": [{"type": "command", "command": "bash \"$TEST_HOME/hooks/user-stop-hook.sh\""}]}
    ]
  }
}
JSON

CODEX_HOME="$TEST_HOME" "$REPO_ROOT/install-codex.sh"
CODEX_HOME="$TEST_HOME" "$REPO_ROOT/install-codex.sh"

# Managed skills live only in the agents dir, current content, foreign skills untouched.
test -f "$AGENTS/zeno/SKILL.md"
test -f "$AGENTS/zeno/references/arbitration.md"
test ! -e "$AGENTS/zeno/references/stale-export.md"
test -f "$AGENTS/foreign-skill/keep.txt"
grep -qx zeno "$TEST_ROOT/agents/.zenodotus-managed-skills"
# The legacy managed set is gone from $CODEX_HOME/skills; Codex's and the user's own remain.
test ! -e "$TEST_HOME/skills/zeno"
test ! -e "$TEST_HOME/skills/obsolete-skill"
test -f "$TEST_HOME/skills/.system/keep.txt"
test -f "$TEST_HOME/skills/user-skill/keep.txt"
test ! -e "$TEST_HOME/.zenodotus-managed-skills"
test ! -e "$HOME/.agents"
cmp -s "$REPO_ROOT/hooks/codex/zeno-cost-tracker.sh" "$TEST_HOME/hooks/zeno-cost-tracker.sh"
test -x "$TEST_HOME/hooks/zeno-cost-tracker.sh"
test -f "$TEST_HOME/hooks/zeno-session-start.sh"

python3 - "$TEST_HOME/hooks.json" <<'PY'
import json
import sys

with open(sys.argv[1]) as hooks_file:
    data = json.load(hooks_file)

commands = [
    hook["command"]
    for entries in data["hooks"].values()
    for entry in entries
    for hook in entry.get("hooks", [])
]
assert sum(command.endswith("/hooks/zeno-session-start.sh\"") or command.endswith("/hooks/zeno-session-start.sh'") for command in commands) == 1
assert sum("zeno-cost-tracker.sh" in command for command in commands) == 1
assert any("zeno-cost-tracker.sh" in h["command"] for e in data["hooks"]["Stop"] for h in e.get("hooks", []))
assert sum("user-stop-hook.sh" in command for command in commands) == 1
assert sum(command.endswith("/bin/my-zeno-session-start.sh\"") for command in commands) == 1
PY

# A custom CODEX_HOME without ZENO_AGENTS_SKILLS_DIR is refused before anything is written: a
# sandboxed CODEX_HOME must never reach the user's real ~/.agents.
SANDBOX_HOME="$TEST_ROOT/sandbox-home"
mkdir -p "$SANDBOX_HOME"
if env -u ZENO_AGENTS_SKILLS_DIR HOME="$SANDBOX_HOME" CODEX_HOME="$TEST_ROOT/sandbox-codex" \
    "$REPO_ROOT/install-codex.sh" >/dev/null 2>&1; then
  echo "custom CODEX_HOME without ZENO_AGENTS_SKILLS_DIR unexpectedly installed" >&2
  exit 1
fi
test ! -e "$SANDBOX_HOME/.agents"
test ! -e "$TEST_ROOT/sandbox-codex"

# A skills dir that is not a dedicated `skills` folder (e.g. $HOME) is refused before anything is
# removed; same-named folders there must survive.
BAD_DIR_HOME="$TEST_ROOT/bad-dir-home"
mkdir -p "$BAD_DIR_HOME/documentation"
printf 'mine\n' > "$BAD_DIR_HOME/documentation/notes.txt"
if HOME="$BAD_DIR_HOME" CODEX_HOME="$BAD_DIR_HOME/.codex" ZENO_AGENTS_SKILLS_DIR="$BAD_DIR_HOME" \
    "$REPO_ROOT/install-codex.sh" >/dev/null 2>&1; then
  echo "non-dedicated skills dir unexpectedly accepted" >&2
  exit 1
fi
test -f "$BAD_DIR_HOME/documentation/notes.txt"

# The default CODEX_HOME written with a trailing slash is not a "custom" one.
SLASH_HOME="$TEST_ROOT/slash-home"
mkdir -p "$SLASH_HOME"
env -u ZENO_AGENTS_SKILLS_DIR HOME="$SLASH_HOME" CODEX_HOME="$SLASH_HOME/.codex/" \
  "$REPO_ROOT/install-codex.sh" >/dev/null
test -f "$SLASH_HOME/.agents/skills/zeno/SKILL.md"

# An unsafe name in either manifest stops the install before anything is removed.
for which in agents legacy; do
  UNSAFE_HOME="$TEST_ROOT/unsafe-$which/codex"
  UNSAFE_AGENTS="$TEST_ROOT/unsafe-$which/agents/skills"
  mkdir -p "$UNSAFE_HOME/skills/zeno" "$UNSAFE_AGENTS/zeno"
  printf 'must survive\n' > "$UNSAFE_HOME/skills/zeno/sentinel.txt"
  printf 'must survive\n' > "$UNSAFE_AGENTS/zeno/sentinel.txt"
  if [ "$which" = agents ]; then
    printf 'zeno\n../escape\n' > "$TEST_ROOT/unsafe-$which/agents/.zenodotus-managed-skills"
  else
    printf 'zeno\n../escape\n' > "$UNSAFE_HOME/.zenodotus-managed-skills"
  fi
  if CODEX_HOME="$UNSAFE_HOME" ZENO_AGENTS_SKILLS_DIR="$UNSAFE_AGENTS" "$REPO_ROOT/install-codex.sh"; then
    echo "unsafe $which manifest unexpectedly succeeded" >&2
    exit 1
  fi
  test -f "$UNSAFE_HOME/skills/zeno/sentinel.txt"
  test -f "$UNSAFE_AGENTS/zeno/sentinel.txt"
done

echo "Codex installer managed-surface test passed"
