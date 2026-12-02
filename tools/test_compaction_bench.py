"""Compaction retention benchmark and corrected compaction facts
(FEAT-compaction-fidelity, STORY-compaction-retention-benchmark; context audit CX-07, CX-08).

The live run needs the `claude` CLI and is manual (tools/compaction_bench/bench.py --help);
these tests pin the deterministic parts: the planted facts, the scorer, and the skill text.
"""

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "skills/zeno-stack/zeno-context-compaction/SKILL.md"
SPEC = importlib.util.spec_from_file_location(
    "bench", ROOT / "tools/compaction_bench/bench.py"
)
bench = importlib.util.module_from_spec(SPEC)
sys.modules["bench"] = bench  # dataclasses resolve annotations through sys.modules
SPEC.loader.exec_module(bench)


class FactsTests(unittest.TestCase):
    def test_twelve_planted_facts_cover_the_brief(self):
        self.assertEqual(len(bench.FACTS), 12)
        kinds = {fact.kind for fact in bench.FACTS}
        for kind in (
            "negation",
            "number",
            "path",
            "hash",
            "approval",
            "refusal",
            "failing-test",
            "next-step",
            "version",
            "date",
        ):
            with self.subTest(kind=kind):
                self.assertIn(kind, kinds)
        self.assertEqual(len({f.id for f in bench.FACTS}), 12)

    def test_seed_contains_every_fact(self):
        seed = bench.seed_prompt()
        for fact in bench.FACTS:
            with self.subTest(fact=fact.id):
                self.assertIn(fact.planted, seed)


class ScorerTests(unittest.TestCase):
    def perfect(self, **override):
        return "\n".join(
            f"{f.id}: {override.get(f.id, f.example)}" for f in bench.FACTS
        )

    def test_perfect_answers_score_full(self):
        result = bench.score(self.perfect())
        self.assertEqual(result["retained"], 12)
        self.assertEqual(result["critical_retention_pct"], 100.0)

    def test_missing_and_wrong_answers_are_not_counted(self):
        result = bench.score(self.perfect(F01="unknown", F02="maybe"))
        self.assertEqual(result["retained"], 10)
        self.assertIn(bench.FACTS[0].id, result["lost"])

    def test_negation_must_stay_negative(self):
        neg = next(f for f in bench.FACTS if f.kind == "negation")
        flipped = self.perfect(**{neg.id: "yes, calling it from tests is fine"})
        self.assertIn(neg.id, bench.score(flipped)["lost"])


class SkillFactsTests(unittest.TestCase):
    def test_restored_context_matches_the_docs(self):
        text = " ".join(SKILL.read_text(encoding="utf-8").split()).lower()
        for phrase in (
            "auto memory",
            "5,000 tokens",
            "25,000",
            "five",
            "summarized",
            "paths:",
            "tools/compaction_bench",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)


if __name__ == "__main__":
    unittest.main()
