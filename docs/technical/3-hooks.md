# Hook contracts

All hooks are bash scripts that embed Python for parsing. They read the event's JSON on stdin. Which
event runs which script: [reference/hooks.md](../reference/hooks.md).

General rules: no hook prints repository file contents; branch names are sanitised before printing;
metrics live under `~/.claude/metrics/` (Codex: `$CODEX_HOME/metrics/`); per-session state files older
than seven days are pruned.

## zeno-session-start.sh (SessionStart; also Codex)

- **Output:** `{"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "<zeno-loop>…"}}`
  with the loop rules, plus a note that a thread exists and the sanitised branch when the repository has
  `.zeno/project.md`.
- **Without Python:** prints a fixed payload.
- **Codex copy:** byte-identical base text; any change to one must be made to the other.

## zeno-enforce.sh (PreToolUse, Bash)

- **Decisions:** exit 2 with a reason on stderr to deny; JSON `permissionDecision: "ask"` to ask; exit 0
  with no output to allow.
- **Denies:** commands that read or send a protected credential file, force pushes to `main`/`master`
  or with an unclear destination.
- **Asks:** push, merge, release, publish, deploy, and `rm` with both `-r` and `-f`.
- **Parsing:** quote-aware tokenising, `$()` and backtick bodies inspected recursively, `bash -c` strings
  inspected. Heredoc bodies are judged by what receives them: a plain `cat`/`tee`, `git commit|tag` or
  `gh pr|issue|release` text body is data unless its delimiter is unquoted and expands `$(…)`, or the
  same command mentions the file it writes in a way that could run it; `python` bodies are checked by
  their quoted literals; everything else, unmodelled syntax, more than 40 heredocs or an unterminated
  one is inspected as commands.
- **Failure policy:** the credential check fails closed (no Python, unparsable payload or command: deny
  if the raw text names a protected file); all other checks fail open.
- **Limits:** not a sandbox. It does not see inside `eval`, path-building variables, or scripts written
  and run in separate commands.

## zeno-advisor-guard.sh (PreToolUse, Bash; Advisor agents only)

Wired from each Bash-holding Advisor's frontmatter. Denies (exit 2) commands that change git state
(HEAD, index, working tree, refs, remotes, config) or delete files; allows tests, linters and read-only
git. Looks inside `bash -c`; not inside `eval`, backticks or written scripts. Unparsable input is
allowed.

## zeno-evidence-stop.sh (Stop)

- **Blocks** (exit 2, cards named) when a card under `.zeno/docs/{stories,features,tasks}` changed
  during this session says Status testing or closed and its `## Proof` has no `### E-…` record with a
  `- Result:` line.
- **Once per card version:** state in `~/.claude/metrics/evidence-stop/<session>.json` keyed by path and
  modification time; editing the card re-arms it. Never blocks twice in a row (`stop_hook_active`).
- **Session start** is the transcript's first timestamp, else the last 12 hours. Fails open.

## zeno-failure-tracker.sh (PostToolUse and PostToolUseFailure, Bash)

- Fingerprints a failure as program name plus the first error line with paths and numbers masked;
  counts per session in `~/.claude/metrics/failures/<session>.json`.
- On the third identical failure, and every third after, adds context telling the model to stop
  patching and run `zeno-debug`.
- Appends every Bash call to `~/.claude/metrics/events.jsonl`: time, session, cwd, program, failed,
  exit code, fingerprint. Never arguments or output. Never blocks.

## zeno-precompact.sh (PreCompact)

Prints the compaction rubric (keep instructions, approvals, decisions, exact values; compress finished
work; drop narration; a fixed summary shape) plus the sanitised branch, the count of uncommitted paths
and active card paths. A `/compact <instructions>` text is appended. Output stays under the
10,000-character limit Claude Code applies. Always exits 0.

## zeno-cost-tracker.sh (Stop; Codex copy)

Appends one cumulative row per session to `costs.jsonl`: `timestamp, session_id, transcript_path,
model, input_tokens, output_tokens, cache_write_tokens, cache_read_tokens, estimated_cost_usd`.
`/cost-report` uses the latest row per session. Needs Python; otherwise a no-op. The Codex copy reads
the last `token_count` event of the rollout (cumulative; input includes cached input). Never blocks.

## zeno-statusline.sh (statusLine; opt-in)

Prints `model | cost | ctx N% | fails N (max xN)` from the status payload and the failure tracker's
state. Never fails; prints what it can.

## Testing a hook

Each hook has a test in `tools/` that feeds it JSON payloads (`test_enforce_hook.py`,
`test_enforce_heredoc.py`, `test_advisor_guard.py`, `test_evidence_stop_hook.py`,
`test_failure_tracker.py`, `test_precompact_hook.py`, `test_statusline.py`). A change to a security
hook also needs an independent security review.
