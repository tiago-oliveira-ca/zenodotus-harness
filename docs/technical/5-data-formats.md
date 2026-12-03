# Data formats

## `.zeno/` cards

Templates live in `skills/zeno/references/*-template.md`. Each card is Markdown with a header block
(`**Status:** backlog | development | testing | closed`, parent, tier evidence, goal, owner, updated)
and fixed sections:

| Card | Sections |
|---|---|
| Epic | Scope, Features list, Decisions, Outcome |
| Feature | Scope, Domain & Architecture (DDD), Story list (FDD), Decisions, Outcome |
| Story | Scope, Acceptance criteria (ATDD), Scenarios (BDD), Task list, Proof, Decisions, Outcome |
| Task, SubTask | Description, Proof, Decisions, Outcome |

Task lists link children as `- [ ] TASK-<slug> → \`../tasks/TASK-<slug>.md\``; the last Task carries
`[documentation]`.

**`project.md` budget** (checked by `check_lifecycle.py .zeno/project.md`): at most 24 KB, State at most
5 lines, Next step at most 3, Decisions and Proof at most 10 entries each, no closed rows in the
index, no card ids in the Closed column. Overflow moves verbatim to `docs/archive/core-history.md`.

`python3 skills/zeno/scripts/check_lifecycle.py <card> --gate route|review` checks card integrity only
(required sections, linked children, documentation task, evidence records); it does not check truth,
execution or approval.

## Evidence record

Defined in `skills/zeno/references/evidence-contract.md`; one per claim, under `## Proof`:

```markdown
### E-<id>
- Claim: <outcome claimed>
- Required: yes | no
- Kind: check | review
- Result: pass | fail | blocked | not_run | not_applicable
- Evidence: <command and observed result, or reviewer and verdict>
- Revision: <commit or named working-tree snapshot>
- Environment: <OS, runtime, configuration>
- Owner: <who observed it or must>
```

Optional: `- Reason:` (required for not_applicable), `- Supersedes: E-<old>`. Gate outcomes are pass,
fail or blocked; a missing required record blocks.

## Audit findings (`findings.json`)

Schema: `skills/zeno-stack/zeno-codebase-audit/assets/findings.schema.json` (version `1.0`);
`scripts/validate_findings.py` enforces it plus cross-field rules.

- `audit`: `repository`, `commit`, `mode` (quick, pull-request, full, targeted, readiness, regression,
  remediation), `date`.
- Each finding: `id` (`F-` plus eight hex digits; compute with `validate_findings.py --id <rule> <path>
  <symbol> <classification>`), `title`, `category`, `classification`, `severity`, `confidence`,
  `priority`, `location {path, lines?, symbol?}`, `standard {source, section, rule_id?}` or
  `external_reference`, `evidence` (non-empty strings), `impact`, `remediation`, `verification`,
  `status`.
- Rules: a standards violation cites a standard; defects, vulnerabilities and architectural or
  performance defects cite a standard or an external reference; confirmed defects, vulnerabilities and
  performance defects need medium or high confidence; ids are unique.

## Metrics files

| File | Written by | Row or content |
|---|---|---|
| `~/.claude/metrics/costs.jsonl` | cost tracker | one cumulative cost row per session per Stop |
| `~/.claude/metrics/events.jsonl` | failure tracker | one row per Bash call, no arguments or output |
| `~/.claude/metrics/failures/<session>.json` | failure tracker | failure fingerprints and counts |
| `~/.claude/metrics/evidence-stop/<session>.json` | evidence hook | card versions already reported |
| `$CODEX_HOME/metrics/costs.jsonl` | Codex cost tracker | same row schema |

## Codex compaction block

Written by `tools/codex/compact_prompt.py <config.toml> <stamp>` at the start of `config.toml`:

```toml
# >>> zenodotus compact prompt
# Managed by install-codex.sh. To use your own, replace this whole block with your compact_prompt.
# sha256: <sha256 of the prompt text>
compact_prompt = '''
<prompt>'''
# <<< zenodotus compact prompt
```

The script leaves the file alone when it is unreadable, not valid TOML, read-only, already sets
`compact_prompt` or `experimental_compact_prompt_file`, has an incomplete or edited block, or would
change any other value. It verifies the result parses to the same settings plus the prompt, writes a
private backup (`config.toml.bak-<stamp>`, unique name), and replaces the file atomically, following a
symlink and keeping the file mode. It never raises into the installer.
