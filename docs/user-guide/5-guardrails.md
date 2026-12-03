# Guardrails you will notice

Hooks run on Claude Code events. What each one does to your session:

| You see | Cause | What to do |
|---|---|---|
| A shell command is denied with "references a protected credential file" | `zeno-enforce.sh`: the command reads or sends a credential file (`.env`, keys, `credentials.json`, …) | Keep the value private. Use the project’s approved credential provider or ask the owner to complete that step. Templates (`.env.example`, `.sample`, `.template`) are allowed |
| A shell command is denied for a force push | Force pushes to `main` or `master`, or with no clear destination, are denied | Push to a branch |
| A confirmation prompt for push, merge, release, publish, deploy or `rm -rf` | `zeno-enforce.sh` asks instead of allowing | Approve or decline |
| The model is told to stop and debug after repeated failures | `zeno-failure-tracker.sh`: the same failing command for the third time | Let it run `zeno-debug`; it will look for the root cause |
| The session will not stop, naming cards | `zeno-evidence-stop.sh`: a card changed this session claims testing or closed without an evidence record | Record the evidence or set the status back; it asks once per card version |
| A reviewer agent cannot run `git checkout` or delete files | `zeno-advisor-guard.sh` on read-only agents | Expected; the reviewer reads only |

Text in a heredoc that only mentions a credential file (a commit message, documentation) is allowed;
code that would read one is not. The check is a safety net, not a sandbox: it cannot see inside
`eval`, variables that build a path, or a script written and run in separate commands.

## What runs quietly

- **Session start:** reminds the model that the loop is mandatory and, if the repository has a
  `.zeno/project.md`, that a thread exists. It injects no file contents.
- **Compaction:** gives every compaction a rubric (keep instructions, approvals, decisions and exact
  values; drop narration) plus the branch, the count of uncommitted files and the active card paths.
- **Cost:** after each turn, records cumulative token use and estimated cost to
  `~/.claude/metrics/costs.jsonl` for `/cost-report`.
- **Command log:** each shell call adds one line to `~/.claude/metrics/events.jsonl` with the program
  name and exit code, never its arguments or output.

## Turning a hook off

Remove its entry from `~/.claude/settings.json`. Reinstalling adds it back. Contracts and failure
behaviour: [Hook contracts](../technical/3-hooks.md).

## Status line (optional)

Install with `ZENO_STATUSLINE=1 ./install.sh` to show model, session cost, context used and failures,
for example `Sonnet 5.5 | $1.23 | ctx 43% | fails 4 (max x3)`. It is added only when you have no
status line.
