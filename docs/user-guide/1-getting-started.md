# Getting started

Zenodotus is a library of skills, agents, commands and hooks for Claude Code and the Codex CLI. Its
centre is the **zeno loop**: every non-trivial coding task goes through Scope, Route, Execution and
Review, with the plan and the evidence kept in a `.zeno/` folder in your repository. The rest of the
library supplies the standards and specialists the loop calls on.

## Requirements

| | macOS | Linux | Windows |
|---|---|---|---|
| Shell | bash (built in) | bash | Git for Windows (Git Bash), or WSL |
| Python | 3.8+ | 3.8+ | 3.8+ from python.org, on `PATH` |
| Codex target | Python 3.11+ | Python 3.11+ | Python 3.11+ |
| `git` | required | required | required |

Python runs the installers and most hooks. Without it, the session hook falls back to a fixed
message, the cost tracker does nothing, and the secret-file check denies any command that mentions
a protected file. The Microsoft Store `python3` alias is skipped.

## Install

```sh
git clone https://github.com/tiago-oliveira-ca/zenodotus-harness.git
cd zenodotus-harness
./install.sh                    # Claude Code (default)
./install.sh --target codex     # Codex CLI
./install.sh --target all       # both
```

On Windows run `.\install.ps1 --target all` from PowerShell. It finds Git Bash and runs `install.sh`.
If local PowerShell policy blocks the script, follow your administrator’s approved installation procedure. Inside WSL, `./install.sh`
installs into the WSL home, not your Windows profile.

Restart Claude Code or Codex afterwards: both read the skill list and hooks when a session starts.

## What the installer changes

**Claude Code** (`~/.claude`, or `CLAUDE_HOME`):

- Copies `skills/`, `agents/`, `commands/` and the hook scripts. It never deletes; same-named files are overwritten. DRIFT compares top-level names only. A retired nested skill or reference can remain after an update.
- Installs `CLAUDE.md`, saving the previous one as `CLAUDE.md.bak-<timestamp>` when it differs.
- Adds the hooks to `settings.json` (backed up first) without touching your own hooks, and adds
  `Read` deny rules for common credential files (`.env`, `.env.local`, `*.pem`, `*.key`,
  `~/.aws/credentials` and others). Templates such as `.env.example` stay readable.

**Codex** (`~/.codex`, or `CODEX_HOME`; skills in `~/.agents/skills`, or `ZENO_AGENTS_SKILLS_DIR`):

- Generates a Codex version of the library (agents and commands are folded into the skills that own
  them) and installs it. Before installing, compare your custom skill names with the generated top-level directories. Move or back up collisions. Even on first install, the installer replaces each matching directory and its contents.
- Installs `AGENTS.md` (old copy saved as `AGENTS.md.bak-<timestamp>`) and registers two hooks in
  `hooks.json`. Codex asks you once to trust each new hook.
- Adds a marked `compact_prompt` block to `config.toml`, after a backup, unless you set your own.
  See [Codex](6-codex.md).

## Settings

| Variable | Effect |
|---|---|
| `CLAUDE_HOME` | Redirect copied files and settings. SessionStart and cost-tracker registrations still reference the default home, so inspect their commands before using a custom installation |
| `CODEX_HOME` | Install Codex files here instead of `~/.codex` (then also set `ZENO_AGENTS_SKILLS_DIR`) |
| `ZENO_AGENTS_SKILLS_DIR` | Where Codex skills go; must be a folder named `skills` |
| `ZENO_STATUSLINE=1` | Also install the Zeno status line, if you have none |

Preview into a fresh output path with the commands in the [Codex guide](6-codex.md#preview).

## Check that it works

Start a session in any git repository and ask for a change, for example "add input validation to the
signup form". The model should load the `zeno` skill and start at Scope. In Claude Code you can also
type `/zeno status`. `ls ~/.claude/skills` shows the installed skills; the [reference](../reference/skills.md)
lists them all.

## Update

Pull the repository and run the installer again. It is idempotent. Restart the session afterwards.

## Uninstall

Close active sessions and make a private copy of the current configuration before removing anything. Both targets can share their installation directories with personal or other tools' files.

- For Claude Code, compare the installed files with the source revision you installed. Remove individually identified Zeno files from the skills, agents, commands and hooks directories. Preserve locally modified or ambiguous files for review.
- For Codex, inspect the manifest beside the installed skills directory, including its entries and any local additions inside those directories. Remove the identified managed skills and Zeno hook scripts. Keep unrelated skill directories.
- Review changes to Claude's `settings.json` and Codex's `hooks.json` separately. Remove only the identified registrations. Keep credential-deny rules if they still protect other workflows. Check for an optional Zeno status line before removing its script.
- Compare instruction files and configuration with a backup from the intended date. Each timestamped backup represents the file immediately before that particular update. Merge any personal changes made since. Remove the entire marked Zeno compaction block if present, then restart and check the remaining skills and hooks.
