#!/usr/bin/env bash
# Zenodotus installer for Claude Code and Codex CLI, on macOS, Linux, WSL and Windows (Git Bash;
# use install.ps1 from PowerShell). Mirrors the single-source library into the target's home and
# self-wires the always-on SessionStart hook (and, for Claude Code, the Stop cost-tracker).
# Copy-only (no --delete), idempotent.
#
#   ./install.sh                         Claude Code only (default; unchanged behaviour)
#   ./install.sh --target codex          Codex CLI only
#   ./install.sh --target all            both
#   ./install.sh --target codex -- --dry-run --out <dir>    extra args after `--` go to install-codex.sh
#
# Environment: CLAUDE_HOME (default ~/.claude), CODEX_HOME (default ~/.codex).

set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=tools/install-common.sh
. "$SRC/tools/install-common.sh"

TARGET="claude"
CODEX_ARGS=()
usage() {
  cat <<'USAGE'
Usage: ./install.sh [--target claude|codex|all] [-- <extra args for install-codex.sh>]

  --target claude   install into ~/.claude (default)
  --target codex    install into ~/.codex  (needs Python 3.11+)
  --target all      install both
  -h, --help        show this help

Windows: run this from Git Bash, or run install.ps1 from PowerShell.
USAGE
}
while [ $# -gt 0 ]; do
  case "$1" in
    --target) [ $# -ge 2 ] || { echo "error: --target needs a value" >&2; usage >&2; exit 2; }; TARGET="$2"; shift 2 ;;
    --target=*) TARGET="${1#--target=}"; shift ;;
    -h|--help) usage; exit 0 ;;
    --) shift; CODEX_ARGS=("$@"); break ;;
    *) echo "error: unknown argument: $1" >&2; usage >&2; exit 2 ;;
  esac
done
case "$TARGET" in
  claude|codex|all) ;;
  *) echo "error: --target must be claude, codex or all (got '$TARGET')" >&2; exit 2 ;;
esac

detect_os
case "$TARGET" in codex|all) find_python 11 ;; *) find_python 8 ;; esac
echo "Zenodotus installer: os=$ZENO_OS target=$TARGET python=$PY"

DEST="${CLAUDE_HOME:-$HOME/.claude}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"

install_claude() {
echo "Zenodotus → installing into: $DEST"
mkdir -p "$DEST/skills" "$DEST/agents" "$DEST/commands" "$DEST/hooks"

# --- Skills / agents / commands / hooks (preserves nested sub-skills) ---
# hooks: copy only the Claude-target *.sh scripts — hooks/codex/ belongs to install-codex.sh's
# target and must not pollute ~/.claude/hooks (it also broke the "2 hooks" inventory count).
cp -R "$SRC/skills/."   "$DEST/skills/"
cp -R "$SRC/agents/."   "$DEST/agents/"
cp -R "$SRC/commands/." "$DEST/commands/"
cp "$SRC"/hooks/*.sh    "$DEST/hooks/"
chmod +x "$DEST"/hooks/*.sh 2>/dev/null || true
echo "  ✓ skills / agents / commands / hooks mirrored"

# --- CLAUDE.md: back up before overwriting (never clobber silently) ---
if [ -f "$DEST/CLAUDE.md" ] && ! cmp -s "$SRC/CLAUDE.md" "$DEST/CLAUDE.md"; then
  cp "$DEST/CLAUDE.md" "$DEST/CLAUDE.md.bak-$STAMP"   # keep the old version
  cp "$SRC/CLAUDE.md" "$DEST/CLAUDE.md"               # then install the new one
  echo "  ✓ CLAUDE.md updated (previous saved to CLAUDE.md.bak-$STAMP)"
else
  cp "$SRC/CLAUDE.md" "$DEST/CLAUDE.md"
  echo "  ✓ CLAUDE.md installed"
fi

# --- Self-wire the SessionStart, Stop and PreToolUse hooks and the secret-file deny rules into
#     settings.json (idempotent; the user's own hooks and rules are kept) ---
# NOTE: this must be settings.json, not settings.local.json. Claude Code only recognizes
# settings.local.json as a PROJECT-scoped file (<repo-root>/.claude/settings.local.json,
# read when $HOME is a git repo root and the CLI is launched from within it). A file at
# the literal global path $HOME/.claude/settings.local.json is never loaded — writing hooks
# there silently no-ops forever. See https://code.claude.com/docs/en/settings.md.
SETTINGS="$DEST/settings.json"
"$PY" - "$SETTINGS" "$STAMP" "$(to_native_path "$HOME/.claude")" \
  "SessionStart" "$SRC/session-hook.fragment.json" "zeno-session-start.sh" \
  "Stop" "$SRC/cost-hook.fragment.json" "zeno-cost-tracker.sh" \
  "PreToolUse" "$SRC/enforce-hook.fragment.json" "zeno-enforce.sh" \
  "Stop" "$SRC/evidence-hook.fragment.json" "zeno-evidence-stop.sh" \
  "PostToolUse" "$SRC/failure-hook.fragment.json" "zeno-failure-tracker.sh" \
  "PostToolUseFailure" "$SRC/failure-hook.fragment.json" "zeno-failure-tracker.sh" \
  "PreCompact" "$SRC/precompact-hook.fragment.json" "zeno-precompact.sh" \
<<'PY'
import json, os, shlex, sys, shutil
from pathlib import Path

settings_path, stamp, default_home = sys.argv[1:4]
settings_name = os.path.basename(settings_path)
specs = list(zip(sys.argv[4::3], sys.argv[5::3], sys.argv[6::3]))  # (event, fragment_path, marker)

data = {}
if os.path.exists(settings_path):
    try:
        data = json.load(open(settings_path, encoding="utf-8"))
    except Exception:
        print(f"  · {settings_name} unreadable — leaving it alone; register hooks by hand.")
        sys.exit(0)

hooks = data.setdefault("hooks", {})
changed = False

def has_marker(entries, marker):
    return any(marker in h.get("command", "")
               for e in entries for h in e.get("hooks", []))

def is_ours(command, script):
    """True only for the command these installers write: `bash|sh <dir>/hooks/<script>`.

    A substring match would also catch a user's wrapper such as ~/bin/my-zeno-session-start.sh.
    """
    import shlex
    try:
        tokens = shlex.split(command)
    except ValueError:
        return False
    return (
        len(tokens) == 2
        and os.path.basename(tokens[0]) in ("bash", "sh")
        and os.path.basename(tokens[1]) == script
        and os.path.basename(os.path.dirname(tokens[1])) == "hooks"
    )


def collapse_duplicates(entries, matches):
    """Keep the first of our hooks; drop later copies under an entry with the same other fields
    (matcher etc.), and drop entries left empty. User hooks and lookalikes are never touched."""
    first_fields, kept, removed = None, [], 0
    for entry in entries:
        fields = {k: v for k, v in entry.items() if k != "hooks"}
        hooks_list = []
        for hook in entry.get("hooks", []):
            if matches(entry, hook):
                if first_fields is None:
                    first_fields = fields
                elif fields == first_fields:
                    removed += 1
                    continue
            hooks_list.append(hook)
        if hooks_list:
            new_entry = dict(entry)
            new_entry["hooks"] = hooks_list
            kept.append(new_entry)
    return kept, removed

for event, fragment_path, marker in specs:
    # A missing/corrupt fragment must not abort the install mid-way with a raw
    # traceback (files are already copied by this point) — skip it with a message.
    try:
        frag = json.load(open(fragment_path, encoding="utf-8"))[event]
    except (OSError, ValueError, KeyError) as exc:
        print(f"  ! {event} hook NOT registered — fragment unusable ({fragment_path}: {exc}); register by hand.")
        continue
    entries = hooks.setdefault(event, [])
    if marker in {"zeno-enforce.sh", "zeno-evidence-stop.sh", "zeno-failure-tracker.sh", "zeno-precompact.sh"}:
        expected = frag[0]
        expected_hook = expected["hooks"][0]
        install_home = Path(settings_path).parent.resolve()
        script_path = install_home / "hooks" / marker
        default_command = expected_hook["command"]
        if os.environ.get("CLAUDE_HOME"):
            expected_hook["command"] = "bash " + shlex.quote(script_path.as_posix())
        is_default_home = install_home == Path(default_home).resolve()

        def matches(entry, hook):
            if (entry.get("matcher", "") != expected.get("matcher", "")
                    or hook.get("type") != expected_hook["type"]):
                return False
            command = hook.get("command", "")
            if is_default_home and command == default_command:
                return True
            # Accept only the literal, safely quoted command emitted by the installer.
            return command == "bash " + shlex.quote(script_path.as_posix())

        present = any(matches(entry, hook) for entry in entries
                      for hook in entry.get("hooks", []))
    else:
        def matches(entry, hook):
            return is_ours(hook.get("command", ""), marker)

        present = has_marker(entries, marker)
    if present:
        collapsed, removed = collapse_duplicates(entries, matches)
        if removed:
            hooks[event] = collapsed
            changed = True
            print(f"  ✓ {event} hook already registered; removed {removed} duplicate registration(s)")
        else:
            print(f"  ✓ {event} hook already registered")
        continue
    entries.extend(frag)
    changed = True
    print(f"  ✓ {event} hook registered in {settings_name}")

# Secret files are denied to the built-in file tools (Read, Grep, Glob, Edit). Additive only: the
# user's own allow/deny/ask rules are never removed or reordered. Shell access is zeno-enforce.sh's.
SECRET_READ_DENY = [
    # Explicit .env variants, not `.env.*`: a glob would also hide .env.example/.sample/.template,
    # which the shell hook deliberately allows and a deny rule cannot carve back out.
    "Read(**/.env)", "Read(**/.env.local)", "Read(**/.env.production)", "Read(**/.env.prod)",
    "Read(**/.env.development)", "Read(**/.env.dev)", "Read(**/.env.staging)",
    "Read(**/.env.test)", "Read(**/.env.*.local)", "Read(**/.secrets)", "Read(**/.netrc)", "Read(**/.pgpass)",
    "Read(**/.npmrc)", "Read(**/.pypirc)", "Read(**/credentials.json)", "Read(**/secrets.json)",
    "Read(**/*.pem)", "Read(**/*.key)", "Read(~/.aws/credentials)",
    "Read(**/id_rsa)", "Read(**/id_ed25519)", "Read(**/id_ecdsa)",
    "Read(**/.aws/credentials)",
    "Read(**/.kube/config)", "Read(**/.docker/config.json)",
]
permissions = data.setdefault("permissions", {})
deny = permissions.setdefault("deny", []) if isinstance(permissions, dict) else None
added = [rule for rule in SECRET_READ_DENY if rule not in deny] if isinstance(deny, list) else []
if not isinstance(deny, list):
    print("  ! permissions.deny is not a list — secret-file deny rules NOT added; add them by hand.")
elif added:
    deny.extend(added)
    changed = True
    print(f"  ✓ {len(added)} secret-file deny rule(s) added to permissions.deny")

# Opt-in status line (model · cost · context · this session's failures). Never replaces one the
# user already set.
if os.environ.get("ZENO_STATUSLINE") == "1":
    if "statusLine" in data:
        print("  · statusLine already set — leaving it (zeno-statusline.sh is in hooks/ if you want it)")
    else:
        script = Path(settings_path).parent.resolve() / "hooks" / "zeno-statusline.sh"
        command = ('bash "$HOME/.claude/hooks/zeno-statusline.sh"'
                   if Path(settings_path).parent.resolve() == Path(default_home).resolve()
                   else "bash " + shlex.quote(script.as_posix()))
        data["statusLine"] = {"type": "command", "command": command}
        changed = True
        print("  ✓ statusLine set to zeno-statusline.sh (ZENO_STATUSLINE=1)")

if changed:
    if os.path.exists(settings_path):
        shutil.copy(settings_path, settings_path + f".bak-{stamp}")
    # Atomic write: a crash mid-write must never leave a truncated settings file.
    import tempfile
    directory = os.path.dirname(os.path.abspath(settings_path))
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".zeno-tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as out:
            json.dump(data, out, indent=2)
        if os.path.exists(settings_path):
            shutil.copymode(settings_path, tmp)
        os.replace(tmp, settings_path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
PY

# --- Assert the installed surface against source by NAME SET, not count (invariant #6) ---
# Copy-only never deletes, so a file pruned or renamed in source lingers in $DEST silently —
# and a rename nets out to zero count drift. Compare sorted name listings for all four dirs.
# (Skills compare visible top-level dirs, same as CLAUDE.md's inventory, so stray hidden dirs
# like .idea don't trip a false drift; hooks compare *.sh only — codex/ is not installed here.)
list_names() {  # $1=dir  $2=mode(dirs|files|sh)
  case "$2" in
    dirs)  find "$1" -maxdepth 1 -mindepth 1 -type d ! -name '.*' -exec basename {} \; ;;
    files) find "$1" -maxdepth 1 -mindepth 1 -type f -name '*.md' -exec basename {} \; ;;
    sh)    find "$1" -maxdepth 1 -mindepth 1 -type f -name '*.sh' -exec basename {} \; ;;
  esac | LC_ALL=C sort
}
drift=0
for spec in "skills dirs" "agents files" "commands files" "hooks sh"; do
  d="${spec%% *}"; mode="${spec##* }"
  extra=$(comm -13 <(list_names "$SRC/$d" "$mode") <(list_names "$DEST/$d" "$mode"))
  missing=$(comm -23 <(list_names "$SRC/$d" "$mode") <(list_names "$DEST/$d" "$mode"))
  if [ -n "$extra" ]; then
    drift=1
    echo "  ! DRIFT in $DEST/$d — not in source (copy-only never deletes; remove by hand):"
    echo "$extra" | sed 's/^/      /'
  fi
  if [ -n "$missing" ]; then
    drift=1
    echo "  ! DRIFT in $DEST/$d — present in source but missing from install:"
    echo "$missing" | sed 's/^/      /'
  fi
done
[ "$drift" = 0 ] && echo "  ✓ name-set drift check clean (skills/agents/commands/hooks)"
sk=$(list_names "$DEST/skills" dirs | wc -l | tr -d ' ')
# Exclude _agent-template.md and REGISTRY.md — reference files, not agents, so this count
# matches the "26 agents" the docs state rather than the 28 files actually in the directory.
ag=$(ls "$DEST/agents" | grep -v -e '^_agent-template\.md$' -e '^REGISTRY\.md$' | wc -l | tr -d ' ')
cm=$(ls "$DEST/commands" | wc -l | tr -d ' ')
echo "  · installed surface: skills=$sk agents=$ag commands=$cm hooks=$(list_names "$DEST/hooks" sh | wc -l | tr -d ' ')"

echo
echo "Done. Zenodotus is the single library — no plugins to enable for it."
}

if [ "$TARGET" = "claude" ] || [ "$TARGET" = "all" ]; then
  install_claude
fi
if [ "$TARGET" = "codex" ] || [ "$TARGET" = "all" ]; then
  echo
  bash "$SRC/install-codex.sh" ${CODEX_ARGS[@]+"${CODEX_ARGS[@]}"}
fi
