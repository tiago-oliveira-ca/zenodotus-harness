# Report contract

Write into the report folder:

| File | Contents |
|---|---|
| `AUDIT_REPORT.md` | The report below |
| `findings.json` | Findings in `assets/findings.schema.json` form; validated with `scripts/validate_findings.py` |
| `standards-matrix.json` | See `standards-resolution.md` |
| `coverage.json` | Components, files and checks assessed or not, with reasons |
| `execution-log.json` | Each command: text, working directory, tool version, exit code, `status` (`pass`, `fail`, `not_run`, `blocked`, `not_applicable`, as in `zeno/references/evidence-contract.md`), short result |

Add `remediation-plan.json` for full audits. Follow the project's own layout when it has one.

## Report sections

1. Executive summary: assessment, top risks, critical and high findings, readiness, immediate actions.
2. Scope and method: repository, commit, mode, components, exclusions, tools, limitations.
3. Inventory: technologies, versions, structure, components.
4. Standards applied, with sources and unresolved conflicts.
5. Architecture: structure, dependencies, concerns; diagrams only where the code supports them.
6. Scorecard with coverage.
7. Findings register (`ID | Category | Severity | Confidence | Priority | Location | Finding | Status`),
   then full detail per finding.
8. Performance: measured, reproduced, statically shown, needs profiling, optional — kept apart.
9. Tests: missing tests, weak assertions, untested critical paths.
10. Technical debt register.
11. Missing practices, mandatory and optional apart.
12. Standards and skills gaps: recommendations only.
13. Readiness evidence; the verdict comes from `zeno-production-audit` (readiness mode hands it the
    findings). Without that pass, state only whether blockers exist.
14. Remediation roadmap: immediate, pre-release, short, medium, long term, with finding ids,
    dependencies and acceptance criteria.
15. Arbitration: rejected, merged and disputed findings, accepted trade-offs.
16. Coverage and limitations.

## A finding

Fields: stable id, a non-empty identity discriminator, title, category, classification, severity, confidence, priority, location (path
plus lines or symbol), standard (source and section) or external reference, evidence, impact,
remediation, verification, status. Add root cause, reproduction, alternatives, effort, related ids
and regression tests when known. For something missing, cite the requirement and the paths searched.

Classifications: confirmed defect, standards violation, security vulnerability, performance defect,
architectural defect, technical debt, missing practice, testing gap, potential risk, improvement,
accepted trade-off. A departure from a recommendation is not a defect.

| Severity | Meaning |
|---|---|
| Critical | Severe security exposure, data loss or systemic failure |
| High | Significant functional, security, reliability or performance impact |
| Medium | Real risk with limited or conditional impact |
| Low | Minor, localized |
| Informational | Observation |

Confidence is separate: high (direct, reproducible evidence), medium (strong but incomplete), low (a
hypothesis). Confirmed defects, vulnerabilities and performance defects need medium or high.
Priority is separate again: P0 now, P1 before the next release, P2 planned, P3 backlog.

Status: open, resolved, not-resolved, not-verifiable (remediation mode), disputed, deferred, merged
(into another finding), rejected (by arbitration), risk-accepted (only when the owner accepted it in
writing; the audit never accepts a risk itself).

## Scoring

Score a dimension 0–100 only when it was assessed, with a stated rubric, as compliant, partially
compliant or noncompliant. Not applicable and Not assessed dimensions are excluded and the remaining
weights renormalized; report coverage next to the score. Default weights: correctness 15, architecture
15, code quality 15, security 15, testing 10, performance 10, reliability 5, data 5, delivery 5,
observability and documentation 5. A project's own approved weights replace these.

A confirmed critical finding is a blocker: never present the audited scope as ready, whatever the
score, and pass it to `zeno-production-audit` as one. When less than half of the weight was
assessed, withhold the overall score or label it provisional.
