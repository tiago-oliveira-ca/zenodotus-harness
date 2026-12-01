"""Regression tests for the PostgreSQL guidance (audit 2026-12-01, PG-01..07).

Each test pins one corrected rule in the skill text, so a later edit cannot quietly
reintroduce the unsafe or inaccurate wording.
"""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REVIEWER = ROOT / "agents" / "zeno-database-reviewer.md"
POSTGRES = ROOT / "skills/code-standards/database-data-modeling/postgres/SKILL.md"
PATTERNS = ROOT / "skills/zeno-stack/zeno-postgres-patterns/SKILL.md"
SEC_REVIEW = ROOT / "skills/zeno-stack/zeno-security-review/SKILL.md"


def flat(path):
    """File text with whitespace collapsed, so wrapped lines still match."""
    return " ".join(path.read_text(encoding="utf-8").split())


class ReviewerTests(unittest.TestCase):
    def test_explain_analyze_is_guarded(self):
        text = flat(REVIEWER)
        self.assertNotIn("Run `EXPLAIN ANALYZE` on anything non-trivial", text)
        self.assertIn("BEGIN READ ONLY", text)
        self.assertNotIn(
            "Use `EXPLAIN ANALYZE` (with `BUFFERS`) only on a `SELECT`", text
        )
        self.assertRegex(text, r"(?i)non-production")
        self.assertRegex(text, r"(?i)production[^.]*(approval|approve)")

    def test_no_unsupported_absolutes(self):
        text = flat(REVIEWER)
        self.assertNotIn("no exceptions", text)
        self.assertNotIn("is a finding, not a curiosity", text)


class PatternsAnalyzeTests(unittest.TestCase):
    def test_patterns_matches_the_reviewer_guard(self):
        text = flat(PATTERNS)
        self.assertNotRegex(text, r"(?i)always (run )?`?EXPLAIN \(ANALYZE")
        self.assertIn("BEGIN READ ONLY", text)

    def test_migrations_do_not_inherit_app_timeouts(self):
        self.assertRegex(
            flat(PATTERNS), r"(?i)migrations? (run )?as (a )?separate role"
        )

    def test_fk_index_is_a_default_not_an_absolute(self):
        text = flat(PATTERNS)
        self.assertNotIn("Add one — every FK", text)
        self.assertNotIn("Every new foreign key has a supporting index", text)


class VersionTests(unittest.TestCase):
    def test_anchor_and_floor_are_supported_versions(self):
        text = flat(POSTGRES)
        self.assertIn("Anchored to **PostgreSQL 19**", text)
        self.assertNotIn("back through PG14", text)
        self.assertRegex(text, r"oldest supported[^.]*\b15\b")
        self.assertRegex(text, r"(?i)end-of-life")

    def test_uuidv7_fallback_offers_app_generated_ids(self):
        self.assertRegex(
            flat(POSTGRES), r"(?i)generate[sd]? (UUIDv7|v7)[^.]*application"
        )


class PatternsTests(unittest.TestCase):
    def test_timeouts_are_per_role(self):
        text = flat(PATTERNS)
        self.assertNotIn("ALTER SYSTEM SET statement_timeout", text)
        self.assertRegex(text, r"ALTER ROLE \w+ SET statement_timeout")

    def test_restart_only_settings_are_marked(self):
        text = flat(PATTERNS)
        self.assertIn("shared_preload_libraries", text)
        self.assertRegex(text, r"(?i)max_connections[^.]*restart")

    def test_defers_ids_and_money_to_owner(self):
        text = flat(PATTERNS)
        self.assertNotIn("IDs use `bigint`", text)
        self.assertNotIn("numeric(10,2)", text)


class AccuracyTests(unittest.TestCase):
    def test_keyset_not_called_constant_time(self):
        for path in (POSTGRES, PATTERNS):
            with self.subTest(path=path.name):
                self.assertNotRegex(
                    flat(path), r"(?i)keyset[^.]*O\(1\)|cursor pagination[^.]*O\(1\)"
                )

    def test_security_review_rls_example_forces_rls(self):
        text = flat(SEC_REVIEW)
        self.assertIn("FORCE ROW LEVEL SECURITY", text)
        self.assertRegex(text, r"Supabase[^.]*auth\.uid\(\)|auth\.uid\(\)[^.]*Supabase")
        self.assertIn("current_setting('app.user_id', true)", text)
        self.assertNotIn("USING (auth.uid() = id)", text)


if __name__ == "__main__":
    unittest.main()
