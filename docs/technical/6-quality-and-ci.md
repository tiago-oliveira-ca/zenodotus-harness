# Quality checks and CI

## Run before any change

```sh
ruff check . && ruff format --check .
python3 tools/check_skills.py
python3 -m unittest discover -s tools -p 'test_*.py'
bash tools/test_install.sh
python3 tools/docs/build_reference.py --check
```

CI (`.github/workflows/ci.yml`) runs the same on Ubuntu, macOS and Windows with Python 3.12 and a
pinned Ruff, plus `bash -n` on every shell script and the Codex installer tests. Actions are pinned to
commit hashes. The harness repository also runs CodeQL.

## What the checks enforce

| Check | Enforces |
|---|---|
| `check_skills.py` | Every `SKILL.md` has frontmatter, a `name` equal to its folder, a description under the length ceiling with a `Trigger on:` list; a skill that reads outside content has an `## Untrusted input` section or an explicit not-applicable marker |
| `ruff` | Lint and format of all Python (target Python 3.8; `tools/codex` 3.11; the audit fixture excluded) |
| Guidance tests | Pinned facts in skills, such as `test_go_standards.py` (also compiles and runs the Go examples when Go 1.25+ is present), `test_workers_guidance.py`, `test_postgres_guidance.py`, `test_rust_guidance.py` |
| Hook tests | Payload-driven tests for every hook |
| Contract tests | `test_arbitration_gates.py`, `test_codebase_audit.py`, `test_check_lifecycle.py`, `test_git_authorization.py` and others |
| `test_docs.py` | The reference matches the source, every link in `docs/` resolves, the index links every page |

Pins assert whole sentences where possible, so that reversing or weakening a rule fails a test; a
substring alone cannot catch an added contradiction.

## Skill evaluations

A skill can carry `evals/evals.json`: prompts, an expected output and gradeable expectations.
`/skill-evals <skill>` runs each prompt in a fresh agent that reads only the skill, then grades every
expectation PASS or FAIL with a quoted line of evidence. Evaluations cost model usage and are not part
of CI. Report them as observations of that run; without a run without the skill, they do not show that
the skill caused the result.

`tools/audit_fixture/` is a seeded repository with an answer key for the codebase audit; `grade.py`
scores a `findings.json` against it by symbol or line overlap, never by wording.

## Delivery rules

Every change goes through the zeno loop, gets a `CHANGELOG.md` entry, and is merged only with explicit approval for each git operation. Changes to security hooks
also get an independent security review.
