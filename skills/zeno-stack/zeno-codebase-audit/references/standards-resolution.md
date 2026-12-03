# Standards resolution

Decide which rules apply to each component before reviewing it, so that every violation can name its
source.

## Where rules come from

1. Security, regulatory and contractual requirements the project states.
2. The project's own decisions: ADRs, `.zeno/` cards, `CLAUDE.md`/`AGENTS.md`, linter and formatter
   configuration.
3. The library's technology owners: `code-standards` (route by its table), the `zeno-stack` leaves,
   `documentation`, `testing`.
4. Library-wide method: `zeno-verify`, `zeno/references/evidence-contract.md`.
5. A named external source (language spec, vendor docs, CWE, OWASP, SEI CERT) only where 1–4 are
   silent. Cite it as external.

A more specific source wins over a more general one at the same level. A project decision overrides a
library default only when it is written down.

## Applicability

For each component record: technology and version (from manifests), the owning skill or skills, and
any rule whose applicability depends on version or architecture. A rule for a layer the component does
not have does not apply; say so instead of reporting it.

## Rule ids

Library rules rarely carry ids. Use a derived id, `<skill path>#<section heading>`, for example
`code-standards/python/references/workers.md#4. Idempotency handshake`. Never edit the source skill to add one.
A finding's stable id is `F-` plus the first eight hex digits of SHA-256 over
`rule|path|symbol|classification|discriminator`, where rule is the derived id, else
`standard.source#section`, else the external reference, else the classification. Record a non-empty,
concise discriminator that distinguishes the issue within the symbol and stays stable as lines move.
The validator recomputes the id. Use `scripts/validate_findings.py --id <rule> <path> <symbol>
<classification> <discriminator>`. Investigate collisions individually before merging findings.

## Conflicts

When two applicable rules disagree, record both, then decide with `zeno/references/arbitration.md`:
specificity, the written project decision, risk, version. Never attribute an external recommendation
to a library skill, never override a standard silently, and list unresolved conflicts in the report.

## Output

`standards-matrix.json`: one entry per component with `technology`, `version`, `rules` (derived id,
source, mandatory or recommended), `missing` and `conflicts`. Gaps in the library itself go to the
report's "Standards and skills gaps" section as recommendations, never as edits.
