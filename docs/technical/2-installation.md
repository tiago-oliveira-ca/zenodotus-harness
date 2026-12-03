# Installers

## Entry points

| Script | Runs on | Does |
|---|---|---|
| `install.sh [--target claude\|codex\|all] [-- args]` | macOS, Linux, WSL, Git Bash | Claude Code install; calls `install-codex.sh` for the Codex target and passes it everything after `--` |
| `install-codex.sh [--dry-run --out DIR]` | same | Codex install, or a dry run that only generates into `DIR` |
| `install.ps1` | PowerShell | Finds Git Bash (skipping the WSL launcher in `System32`) and runs `install.sh` with the same arguments |
| `tools/install-common.sh` | sourced | `detect_os` (sets `ZENO_OS`), `find_python N` (first working Python 3.N+, executing each candidate so the Windows Store stub is skipped), `to_native_path`; forces UTF-8 for Python on Windows |

## Claude Code target (`install.sh`)

1. Finds Python 3.8+.
2. Copies `skills/`, `agents/`, `commands/` and `hooks/*.sh` (not `hooks/codex/`) into `$CLAUDE_HOME`
   (default `~/.claude`). Same-named source files overwrite installed copies. Stale nested files can survive an upgrade. With a custom home, the SessionStart and cost-tracker fragments still point at the default home.
3. Installs `CLAUDE.md`; when the installed one differs it is first saved as `CLAUDE.md.bak-<UTC stamp>`.
4. Merges `settings.json` with an embedded Python step:
   - adds each `*-hook.fragment.json` entry unless an identical command is already there, collapses
     duplicates of its own hooks, and never edits or reorders entries it did not write (it recognises
     its own by the exact `bash|sh <dir>/hooks/<script>` command);
   - adds the `SECRET_READ_DENY` list to `permissions.deny` (explicit `.env` variants, `*.pem`,
     `*.key`, SSH keys, `.netrc`, `.pgpass`, `.npmrc`, `.pypirc`, cloud and container credentials),
     skipping rules already present and refusing if `permissions.deny` is not a list;
   - with `ZENO_STATUSLINE=1` and no existing `statusLine`, wires `zeno-statusline.sh`;
   - saves `settings.json.bak-<stamp>` before writing and writes atomically.
5. Compares visible top-level skill directory names, agent and command Markdown filenames, and hook script filenames. Nested files and content changes are outside this check.

## Codex target (`install-codex.sh`)

1. Finds Python 3.11+ (the generator uses `tomllib`).
2. Refuses a custom `CODEX_HOME` without `ZENO_AGENTS_SKILLS_DIR`, because Codex reads
   `~/.agents/skills` whatever `CODEX_HOME` says; refuses a skills folder not named `skills`, and a
   `CODEX_HOME` containing characters unsafe in a hook command.
3. Generates the tree with `tools/codex/build_codex.py --out <temp>`.
4. Synchronises skills: replaces exactly the top-level skill folders it generated, tracks them in
   `~/.agents/.zenodotus-managed-skills`, removes ones it managed before but no longer generates, preserves unrelated names, replaces colliding user directories even on first install, and removes copies an older version put in `$CODEX_HOME/skills`.
5. Installs `AGENTS.md` (backup when different) and copies `hooks/codex/*.sh`.
6. Merges `hooks.json` the same way as `settings.json` (SessionStart and Stop), atomically.
7. Runs `tools/codex/compact_prompt.py` on `config.toml` (see [data formats](5-data-formats.md#codex-compaction-block)).
8. Checks the managed skill count against the generated tree.

## Idempotence and failure

Both installers run under `set -euo pipefail`. Repeated runs refresh managed files and directories and avoid duplicating hook registrations. Steps
that edit user configuration (settings merge, `hooks.json`, `config.toml`) leave an unreadable file
alone with a message rather than overwrite it. The compaction step never stops the install; it reports
and skips on any error.

## Tests

`tools/test_install.sh` installs both targets into a temporary `HOME` twice and asserts files, hook
registrations (exactly once each), preserved user hooks and permissions, refused unsafe paths and the
compaction block. `tools/codex/test_install_codex.sh` and `test_codex_cost_tracker.sh` cover the Codex
installer and hook. Run them before any change to an installer.
