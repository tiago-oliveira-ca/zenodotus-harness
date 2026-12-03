#!/usr/bin/env bash
# Zenodotus installer — Codex CLI target. Generates the Codex skills tree with
# tools/codex/build_codex.py (transform + fold) and installs it into Codex's global skills folder,
# ~/.agents/skills (override: ZENO_AGENTS_SKILLS_DIR). AGENTS.md and the SessionStart/Stop hooks go
# to $CODEX_HOME (~/.codex). Sibling to install.sh (Claude Code); that script is untouched by this one.
#
# Codex documents ~/.agents/skills as the global location; $CODEX_HOME/skills is the legacy root.
# Skills with the same name in both are not merged — both load, and Codex has been seen preferring
# the ~/.agents copy — so this installer keeps ours in exactly one place and, on upgrade, removes
# the set an earlier version installed into $CODEX_HOME/skills.
#
# Ownership-bounded synchronization from the generator's output: generated top-level skill
# directories are replaced exactly and tracked in a manifest, while Codex-owned `.system` and
# unrelated user skills are preserved. Zero external Python dependencies (stdlib tomllib,
# Python 3.11+ — the same constraint build_codex.py already carries).

set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=tools/install-common.sh
. "$SRC/tools/install-common.sh"
detect_os
find_python 11
DEST="${CODEX_HOME:-$HOME/.codex}"
SKILLS_DEST="${ZENO_AGENTS_SKILLS_DIR:-$HOME/.agents/skills}"
# The hook command registered in hooks.json embeds this path inside double quotes and is run later by
# Codex through a shell, so characters that could break out of the quotes are refused up front.
# (On Git Bash the check runs on the forward-slash form that is actually written, so Windows paths pass.)
case "$(to_native_path "$DEST")" in
  *[\"\$\`\\]*|*$'\n'*|*$'\r'*)
    echo "error: CODEX_HOME contains a character that is unsafe in a hook command (\" \$ \` \\ or a newline): $DEST" >&2
    exit 1 ;;
esac
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
DRY_RUN=0
OUT_DIR=""

while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN=1; shift ;;
    --out) OUT_DIR="$2"; shift 2 ;;
    *) echo "unknown argument: $1" >&2; exit 1 ;;
  esac
done

if [ "$DRY_RUN" = "1" ]; then
  if [ -z "$OUT_DIR" ]; then
    echo "--dry-run requires --out <scratch-dir>" >&2
    exit 1
  fi
  echo "Zenodotus (Codex, dry-run) → generating into: $OUT_DIR"
  "$PY" "$SRC/tools/codex/build_codex.py" --out "$OUT_DIR"
  echo "Dry run only — $DEST and $SKILLS_DEST were not touched."
  exit 0
fi

# Codex reads skills from ~/.agents/skills whatever CODEX_HOME says, so a custom CODEX_HOME does not
# isolate them. Refuse rather than write a sandbox's skills into the real home: the caller must say
# where the skills go.
strip_slash() { local p="$1"; while [ "${#p}" -gt 1 ] && [ "${p%/}" != "$p" ]; do p="${p%/}"; done; printf '%s' "$p"; }
custom_codex_home=0
if [ -n "${CODEX_HOME:-}" ]; then
  given="$(strip_slash "$(to_native_path "$CODEX_HOME")")"
  default="$(strip_slash "$(to_native_path "$HOME/.codex")")"
  [ "$given" != "$default" ] && custom_codex_home=1
fi
if [ "$custom_codex_home" = 1 ] && [ -z "${ZENO_AGENTS_SKILLS_DIR:-}" ]; then
  {
    echo "error: CODEX_HOME is set to $CODEX_HOME but ZENO_AGENTS_SKILLS_DIR is not."
    echo "  Skills install into ZENO_AGENTS_SKILLS_DIR (default \$HOME/.agents/skills, which Codex reads"
    echo "  regardless of CODEX_HOME). Set it explicitly — to a scratch dir for a sandbox, or to"
    echo "  \$HOME/.agents/skills for a real install — and re-run. Nothing was written."
  } >&2
  exit 1
fi

# The skills dir gets top-level folders replaced by name, so it must be a dedicated `skills` folder,
# never $HOME or / (where a generated name such as `documentation` could match the user's own folder).
SKILLS_DEST="$(strip_slash "$SKILLS_DEST")"
if [ "$(basename "$SKILLS_DEST")" != "skills" ] || [ "$SKILLS_DEST" = "/" ] \
   || [ "$SKILLS_DEST" = "$(strip_slash "$HOME")" ]; then
  echo "error: skills dir must be a dedicated folder named 'skills' (got: $SKILLS_DEST). Nothing was written." >&2
  exit 1
fi

echo "Zenodotus → installing skills into: $SKILLS_DEST; AGENTS.md and hooks into: $DEST"
mkdir -p "$DEST"

# --- Generate the transformed+folded skills tree, then sync only the managed surface ---
GEN_BASE="$(mktemp -d)"
GEN_OUT="$GEN_BASE/generated"
trap 'rm -rf "$GEN_BASE"' EXIT
"$PY" "$SRC/tools/codex/build_codex.py" --out "$GEN_OUT"
mkdir -p "$SKILLS_DEST"
MANAGED_SKILLS="$(dirname "$SKILLS_DEST")/.zenodotus-managed-skills"
LEGACY_SKILLS="$DEST/skills"
LEGACY_MANIFEST="$DEST/.zenodotus-managed-skills"
"$PY" - "$GEN_OUT/skills" "$SKILLS_DEST" "$MANAGED_SKILLS" "$LEGACY_SKILLS" "$LEGACY_MANIFEST" <<'PY'
import os
from pathlib import Path
import shutil
import sys
import tempfile

source_root = Path(sys.argv[1])
destination_root = Path(sys.argv[2])
manifest_path = Path(sys.argv[3])
legacy_root = Path(sys.argv[4])
legacy_manifest = Path(sys.argv[5])


def read_manifest(path):
    if not path.exists():
        return set()
    names = {line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()}
    for name in names:
        if name in {".", "..", ".system"} or "/" in name or os.sep in name:
            raise SystemExit(f"unsafe managed skill name in {path}: {name!r}")
    return names


def remove(path):
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)


current = {path.name for path in source_root.iterdir() if path.is_dir()}
previous = read_manifest(manifest_path)
legacy = read_manifest(legacy_manifest)  # validated before anything is removed

managed = previous | current
for name in managed:
    if name in {".", "..", ".system"} or "/" in name or os.sep in name:
        raise SystemExit(f"unsafe managed skill name in manifest: {name!r}")

for name in sorted(managed):
    source = source_root / name
    destination = destination_root / name
    remove(destination)
    if source.is_dir():
        shutil.copytree(source, destination)

manifest_path.parent.mkdir(parents=True, exist_ok=True)
with tempfile.NamedTemporaryFile(
    "w", dir=manifest_path.parent, prefix=f"{manifest_path.name}.", delete=False,
    encoding="utf-8", newline="\n",
) as manifest_file:
    manifest_file.write("".join(f"{name}\n" for name in sorted(current)))
    temporary_manifest = Path(manifest_file.name)
temporary_manifest.replace(manifest_path)

# Upgrade, only once the new copy is in place: the skills an earlier version installed into
# $CODEX_HOME/skills would load alongside the new ones, so remove exactly that recorded set
# (foreign and .system skills are untouched). A failed copy above leaves the old ones in place.
if legacy and legacy_root.resolve() != destination_root.resolve():
    for name in sorted(legacy):
        remove(legacy_root / name)
    legacy_manifest.unlink()
    print(f"  ✓ removed {len(legacy)} previously installed skills from {legacy_root}")
PY
echo "  ✓ skills synchronized (generated + folded; foreign skills preserved)"

# --- AGENTS.md: back up before overwriting (never clobber silently) ---
if [ -f "$DEST/AGENTS.md" ] && ! cmp -s "$SRC/AGENTS.md" "$DEST/AGENTS.md"; then
  cp "$DEST/AGENTS.md" "$DEST/AGENTS.md.bak-$STAMP"
  cp "$SRC/AGENTS.md" "$DEST/AGENTS.md"
  echo "  ✓ AGENTS.md updated (previous saved to AGENTS.md.bak-$STAMP)"
else
  cp "$SRC/AGENTS.md" "$DEST/AGENTS.md"
  echo "  ✓ AGENTS.md installed"
fi

# --- Self-wire the SessionStart and Stop hooks into hooks.json (idempotent) ---
# Confirmed against a live Codex CLI install (0.147.0), not guessed: Codex reads hook
# registrations from $CODEX_HOME/hooks.json — a Claude-Code-settings.json-shaped JSON file
# ({"hooks": {"<Event>": [{"hooks": [{"type": "command", "command": ...}]}]}}) — not from a
# `[[hooks]]` array-of-tables in config.toml as this script originally assumed. config.toml only
# holds a separate `[hooks.state]` trust-hash cache Codex populates once a hooks.json entry has
# been approved; this installer doesn't (and can't safely) forge that trust, so a freshly
# registered hook still needs a one-time interactive approval in Codex before it will fire — see
# STORY-codex-hooks-port's Decisions log. Mirrors install.sh's idempotent JSON-merge pattern
# (marker string in the command, never rewrite existing entries). Registers each event
# independently, only when its own script actually exists under hooks/codex/ — STORY-codex-hooks-port
# landed its two hooks incrementally (SessionStart confirmed live on 0.147.0, Stop on 0.171.0),
# and the per-event gate keeps a removed script from leaving a dangling registration behind.
HOOKS_JSON="$DEST/hooks.json"
HOOKS_SRC_DIR="$SRC/hooks/codex"
if [ -d "$HOOKS_SRC_DIR" ] && ls "$HOOKS_SRC_DIR"/*.sh >/dev/null 2>&1; then
  mkdir -p "$DEST/hooks"
  cp -R "$HOOKS_SRC_DIR/." "$DEST/hooks/"
  for managed_hook in zeno-session-start.sh zeno-cost-tracker.sh; do
    if [ ! -f "$HOOKS_SRC_DIR/$managed_hook" ]; then
      rm -f "$DEST/hooks/$managed_hook"
    fi
  done
  chmod +x "$DEST"/hooks/*.sh 2>/dev/null || true
  HOOKS_DEST_NATIVE="$(to_native_path "$DEST")"
  "$PY" - "$HOOKS_JSON" "$STAMP" "$HOOKS_DEST_NATIVE" "$HOOKS_SRC_DIR" \
    "SessionStart" "zeno-session-start.sh" \
    "Stop" "zeno-cost-tracker.sh" \
<<'PY'
import json, os, sys, shutil

hooks_path, stamp, dest, source_dir = sys.argv[1:5]
hooks_name = os.path.basename(hooks_path)
specs = list(zip(sys.argv[5::2], sys.argv[6::2]))  # (event, script)

data = {}
if os.path.exists(hooks_path):
    try:
        data = json.load(open(hooks_path, encoding="utf-8"))
    except Exception:
        print(f"  · {hooks_name} unreadable — leaving it alone; register hooks by hand.")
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


def collapse_duplicates(entries, script):
    """Keep the first of our hooks; drop later copies under an entry with the same other fields
    (matcher etc.), and drop entries left empty. User hooks and lookalikes are never touched."""
    first_fields, kept, removed = None, [], 0
    for entry in entries:
        fields = {k: v for k, v in entry.items() if k != "hooks"}
        hooks_list = []
        for hook in entry.get("hooks", []):
            if is_ours(hook.get("command", ""), script):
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

def without_marker(entries, marker):
    kept_entries = []
    for entry in entries:
        kept_hooks = [
            hook for hook in entry.get("hooks", [])
            if marker not in hook.get("command", "")
        ]
        if kept_hooks:
            kept_entry = dict(entry)
            kept_entry["hooks"] = kept_hooks
            kept_entries.append(kept_entry)
    return kept_entries

for event, script in specs:
    marker = f"hooks/{script}"
    entries = hooks.setdefault(event, [])
    if not os.path.isfile(os.path.join(source_dir, script)):
        kept_entries = without_marker(entries, marker)
        if kept_entries != entries:
            hooks[event] = kept_entries
            changed = True
            print(f"  ✓ obsolete {event} hook registration removed")
        else:
            print(f"  · {script} not present yet — {event} hook remains unregistered")
        continue
    if has_marker(entries, marker):
        collapsed, removed = collapse_duplicates(entries, script)
        if removed:
            hooks[event] = collapsed
            changed = True
            print(f"  ✓ {event} hook already registered; removed {removed} duplicate registration(s)"
                  f" — Codex may ask once to re-approve hooks listed after it")
        else:
            print(f"  ✓ {event} hook already registered")
        continue
    entries.append({"hooks": [{"type": "command", "command": f"bash \"{dest}/hooks/{script}\""}]})
    changed = True
    print(f"  ✓ {event} hook registered in {hooks_name} (needs one-time approval in Codex)")

if changed:
    if os.path.exists(hooks_path):
        shutil.copy(hooks_path, hooks_path + f".bak-{stamp}")
    # Atomic write: a crash mid-write must never leave a truncated hooks file.
    import tempfile
    directory = os.path.dirname(os.path.abspath(hooks_path))
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".zeno-tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as out:
            json.dump(data, out, indent=2)
        if os.path.exists(hooks_path):
            shutil.copymode(hooks_path, tmp)
        os.replace(tmp, hooks_path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
PY
else
  echo "  · hooks/codex/*.sh not present yet — skipping hook registration (see STORY-codex-hooks-port; not guessed)"
fi

# --- Compaction prompt: one marked block in config.toml, only when the user has not set one ---
"$PY" "$SRC/tools/codex/compact_prompt.py" "$DEST/config.toml" "$STAMP"

# --- Assert managed surface counts; foreign directories are deliberately excluded ---
count_dirs() { find "$1" -maxdepth 1 -mindepth 1 -type d ! -name '.*' | wc -l | tr -d ' '; }
sk=$(wc -l < "$MANAGED_SKILLS" | tr -d ' ')
src_sk=$(count_dirs "$GEN_OUT/skills")
echo "  · managed surface: skills=$sk (generated tree has $src_sk top-level dirs)"
if [ "$sk" != "$src_sk" ]; then
  echo "  ! DRIFT: manifest has $sk top-level dirs but the freshly generated tree has $src_sk"
fi

echo
echo "Done. Zenodotus (Codex target) installed from the same single source as install.sh."
