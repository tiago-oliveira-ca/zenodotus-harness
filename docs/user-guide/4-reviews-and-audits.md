# Reviews and audits

Several skills judge code. Pick by the question you are asking.

| Question | Use | Output |
|---|---|---|
| "Audit this codebase", "what technical debt do we have", "review this PR for risks" | `zeno-stack/zeno-codebase-audit` | A report folder and a validated `findings.json` |
| "Is this ready to ship?" | `zeno-stack/zeno-production-audit` | A ship or block score with named blockers |
| "Is this secure?" while writing code | `zeno-stack/zeno-security-review` | Findings and fixes |
| "Is my agent setup safe?" | `/security-scan` (harness target) | Local scanner findings |
| A language-specific review | `/python-review`, `/react-review`, `/fastapi-review`, or the matching reviewer agent | Review comments by severity |
| Two implementations or reviewers disagree | `zeno/references/arbitration.md` | A recorded decision |

## Codebase audit

The audit reads; it does not change your code. It writes only into the report folder you name
(default `audit/`), and it never installs, migrates, deploys, commits or contacts outside services.

**Modes:** quick, pull-request, full (the default for "audit everything"), targeted, readiness
(findings handed to the production audit for the verdict), regression (compare with an earlier
audit), remediation (check that named findings are fixed).

**What it does:** maps the repository, works out which of the library's standards apply to each
component, runs the project's own build, test and lint commands where they are safe, reviews each
dimension with the skill that owns it, reproduces what it can in isolation, and has every finding
challenged before reporting it.

**What you get:**

| File | Contents |
|---|---|
| `AUDIT_REPORT.md` | Summary, scope, standards applied, scorecard, findings, roadmap, limits |
| `findings.json` | Every finding with location, evidence, severity, confidence and priority |
| `standards-matrix.json`, `coverage.json`, `execution-log.json` | What applied, what was covered, what ran |

Rules worth knowing: a check that did not run says NOT RUN with the reason; dimensions that were not
assessed are left out of the score instead of counting as compliant; a confirmed critical finding
blocks any "ready" statement. To compare two audits:
`python3 <skill>/scripts/compare_audits.py old/findings.json new/findings.json`.

## Production audit

Answers "ready to ship?" from local evidence only, with a score band (blocked, risky, launchable with
caveats, strong) and caps: for example, exposed secrets or non-idempotent payment webhooks keep the
score below 70. It never uploads your code to a scanning service.

## Disagreements

When reviewers or implementations disagree, the loop names the claim, checks the evidence against the
same revision, runs one deciding check, and records the outcome. For competing implementations,
keeping the current code is always an option; a confirmed defect such as a data race, an injection or
data loss rejects a candidate whatever its score; missing evidence blocks rather than counts. A vote
never decides.
