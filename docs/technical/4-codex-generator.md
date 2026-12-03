# Codex generator

`tools/codex/build_codex.py --out DIR` turns the source library into the tree Codex installs. Standard
library only, Python 3.11+ (`tomllib`). It writes only to `DIR` (and refuses a `DIR` that overlaps the
repository or a real `CODEX_HOME`); `install-codex.sh` copies the result into place.

## Steps

1. **Copy skills** into `DIR/skills`, skipping paths excluded by the fold map (for example the
   `evals/evals.json` fixtures).
2. **Rewrite text** (class A substitutions): `.claude/skills` becomes `.agents/skills`, `~/.claude`
   becomes `~/.codex`, `.claude/` becomes `.codex/`, `Claude Code` becomes `Codex`.
3. **Fold agents and commands** (class C): for each entry in `tools/codex/fold-map.toml`, strip the
   source file's frontmatter, prefix the Advisor or Owner role line, and append it as a titled section
   to the target skill file. A target that does not exist is reported as missing and fails the build.
4. **Relocated** entries (only `commands/zeno.md`) are not generated: their behaviour was written into
   the skill by hand.
5. **Report** files written, sections folded, relocated entries, missing targets and errors.

## The fold map

`tools/codex/fold-map.toml` has four parts: `[meta].new_skills` (skills created to receive folds),
`[[excluded]]` (paths not ported, with a reason), `[[agents]]` and `[[commands]]` (name, tier or kind,
target file, section title). `tools/test_codex_fold_map.py` fails when an agent or command is neither
mapped nor excluded, so a new agent cannot silently miss Codex.

## Compaction prompt

`tools/codex/compact-prompt.md` holds the Codex compaction prompt: a short role line followed by the
same rubric as `hooks/zeno-precompact.sh` (with `CLAUDE.md` read as `AGENTS.md`).
`tools/test_codex_compact_prompt.py` checks that every rubric line appears in it, so the two cannot
drift. `tools/codex/compact_prompt.py` writes it into `config.toml`
([data formats](5-data-formats.md#codex-compaction-block)).

## Tests

`tools/codex/test_build_codex.py` (generation), `tools/test_codex_fold_map.py` (coverage),
`tools/codex/test_install_codex.sh` (install), `tools/test_stocktake_codex_paths.py` (path rewrites in
the maintenance skills).
