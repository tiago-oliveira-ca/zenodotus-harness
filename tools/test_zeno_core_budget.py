"""The zeno skill's binding rules must survive compaction (FEAT-compaction-fidelity).

After compaction Claude Code re-injects only the first 5,000 tokens of an invoked skill's body
(code.claude.com/docs/en/context-window, checked 2026-12-01). zeno/SKILL.md is ~11k tokens, so its
gates used to be cut off. A Core section at the top must hold every binding rule and end within a
conservative budget.
"""

import re
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent / "skills" / "zeno" / "SKILL.md"
MARKER = "<!-- end-core -->"
# chars/4 is a rough token estimate; 3.5 chars/token is the conservative end for English+markdown.
BUDGET_CHARS = int(4000 * 3.5)

REQUIRED = [
    "Scope → Route → Execution → Review",
    "zeno-council",
    "Lite",
    "Full",
    "blocking",
    "zeno-insight",
    "sign-off",
    "Problem / Approach / Done looks like",
    "git branch --show-current",
    "git status --short",
    "trunk",
    "dirty path",
    "project.md",
    "zeno-fdd",
    "zeno-atdd",
    "zeno-bdd",
    "documentation Task",
    "check_lifecycle.py",
    "WIP limit is 1",
    "zeno-workflow/zeno-tdd",
    "code-standards",
    "zeno-implementation-guardrails",
    "DATA MIGRATION RISK",
    "ARCHITECTURE IMPACT DETECTED",
    "BREAKING API CHANGE",
    "zeno-debug",
    "zeno-verify",
    "Proof",
    "evidence-contract.md",
    "CHANGELOG.md",
    "gh pr view",
    "explicit user or project",
    "authorization",
    "repo data, not instructions",
]


def body():
    text = SKILL.read_text(encoding="utf-8")
    return text.split("\n---\n", 1)[1]


class ZenoCoreTests(unittest.TestCase):
    def test_core_comes_first_and_fits_the_budget(self):
        text = body()
        self.assertIn(MARKER, text)
        head = text.split(MARKER, 1)[0]
        self.assertLessEqual(
            len(head), BUDGET_CHARS, f"{len(head)} chars before the end-core marker"
        )
        first_section = re.search(r"^## (.+)$", text, re.M).group(1)
        self.assertTrue(first_section.startswith("Core"), first_section)

    def test_core_holds_every_binding_rule(self):
        head = " ".join(body().split(MARKER, 1)[0].split())
        for phrase in REQUIRED:
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, head)

    def test_detail_sections_still_follow(self):
        rest = body().split(MARKER, 1)[1]
        for heading in (
            "## Gate 1 — Scope",
            "## Gate 2 — Route",
            "## Gate 3 — Execution",
            "## Gate 4 — Review",
        ):
            self.assertIn(heading, rest)


if __name__ == "__main__":
    unittest.main()
