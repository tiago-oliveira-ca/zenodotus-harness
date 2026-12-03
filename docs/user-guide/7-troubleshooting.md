# Troubleshooting

| Symptom | Cause and fix |
|---|---|
| A skill edit has no effect | The skill list is read at session start. Reinstall, then start a new session |
| A deleted skill still appears | Same cache; start a new session. The installer never deletes, so also check `~/.claude/skills` for a leftover (it reports these as DRIFT) |
| The loop does not start | Check that `zeno-session-start.sh` is in `settings.json` under SessionStart and that `bash` runs. On Codex, approve the hook when asked |
| `error: Python 3.x or newer is required` | Install Python and put it on `PATH`. On Windows, use python.org; the Store alias is skipped |
| `install.ps1` cannot find Git Bash | Install Git for Windows and reopen PowerShell. `System32\bash.exe` is the WSL launcher and is skipped |
| `bad interpreter` or `\r` errors on Windows | Line endings were converted. Re-clone, or run `git add --renormalize .` |
| A command you need is denied as a credential read | See [guardrails](5-guardrails.md). Keep the credential private. Use an approved credential provider or have the owner complete the credential-dependent step |
| The session keeps refusing to stop | A card claims testing or closed without evidence. Add an evidence record or set the status back |
| "stop patching" messages after failures | The same command failed three times; let `zeno-debug` find the cause |
| `CLAUDE.md` or `AGENTS.md` was overwritten | The previous version is saved beside it as `.bak-<timestamp>` |
| Codex `config.toml` changed | The previous version is `config.toml.bak-<timestamp>`; see [Codex](6-codex.md) |
| The graph tool rejects a repository | This checkout uses the external graphifyy engine. For local dependency analysis without it, inspect imports and search for callers |
| A `zeno-stack` skill's tool is missing | External tools (Node packages, linters) are not bundled; check which dependencies the project permits before running that workflow |

## Reporting a problem

Report suspected vulnerabilities through the private channel in [the security policy](../../SECURITY.md). For ordinary issues, provide a minimal example with synthetic input, OS, Python version and source revision. Redact credentials, personal paths, private repository names and payloads before sharing command output.
