"""Competing implementations are decided by evidence and gates (STORY-arbitration-gates).

Whole sentences are pinned so that a reversed or shortened rule fails. Substring tests cannot catch a
contradiction added somewhere else in the file.
"""

import unittest
from pathlib import Path

SKILLS = Path(__file__).resolve().parent.parent / "skills"
ARBITRATION = SKILLS / "zeno/references/arbitration.md"


def flat(path):
    return " ".join(path.read_text(encoding="utf-8").split())


class ArbitrationGateTests(unittest.TestCase):
    def test_rules(self):
        section = (
            flat(ARBITRATION)
            .split("## Competing implementations")[1]
            .split("## Examples that distinguish")[0]
        )
        for sentence in (
            "Architecture options stay with `zeno-council` and the code-level approach before coding "
            "with `zeno-insight`; this covers implemented candidates.",
            "keeping the current implementation is always a candidate.",
            "If they were already read, say so and derive the frame from the accepted criteria.",
            "Who or which model wrote it is not evidence.",
            "A candidate with a confirmed, unresolved defect of these kinds is rejected whatever its "
            "score: wrong results or data loss; injection, unauthorized access or credential exposure; "
            "memory corruption or undefined behaviour; a data race or deadlock; a broken transaction "
            "boundary; unbounded resource use; unsupported syntax or configuration; a failed mandatory "
            "quality gate; an unaccepted compatibility break; fabricated evidence.",
            "A defect the current implementation already has, that the candidate neither adds nor "
            "worsens and that lies outside the accepted criteria, is recorded instead.",
            "A candidate with an UNKNOWN on a criterion that applies is BLOCKED until it is checked, "
            "and the current implementation stays meanwhile; conditions may cover only other items.",
            "Missing evidence is UNKNOWN, never a number.",
            "A score never decides, and neither does a count of approvals.",
            "Decide on the evidenced difference in the accepted criteria.",
            "If none is material, keep the current implementation, or take the smaller change if the "
            "current one fails the criteria.",
            "ACCEPT, ACCEPT WITH CONDITIONS, MERGE ELEMENTS, REQUEST REVISION, REJECT, BLOCKED or ESCALATE",
            "A merged or revised result is a new candidate and is checked again.",
            "If every candidate is rejected: REQUEST REVISION or ESCALATE.",
            "These choose a candidate; they are not gate outcomes or card Status.",
            "BLOCKED leaves the gate `blocked`, and ACCEPT still needs the Review gate.",
            "constraints, versions and any weights, before reading the candidates.",
            "**Record** on the card: candidates, each criterion's result with evidence",
            "Several passes by one agent are not independent reviewers; say which the review was.",
        ):
            with self.subTest(sentence=sentence[:60]):
                self.assertIn(sentence, section)

    def test_routed(self):
        self.assertIn(
            "- Specialists dispute a claim or ownership, or competing implementations must be judged: "
            "load `references/arbitration.md`.",
            flat(SKILLS / "zeno/SKILL.md"),
        )
        self.assertIn("or two or more implementations compete", flat(ARBITRATION))


if __name__ == "__main__":
    unittest.main()
