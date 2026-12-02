"""Regression tests for the Rust standard (audit 2026-12-01, RS-01..RS-10).

Facts these rules rest on were checked on rustc/cargo 1.97.1 in scratch crates: axum 0.8.9 panics
on `/:id` and accepts `/{id}`; `resolver = "3"`, `[workspace.lints]` and `#[expect(lint, reason)]`
work; `unwrap_used = "deny"` fails clippy.
"""

import json
import re
import unittest
from pathlib import Path

RUST = Path(__file__).resolve().parent.parent / "skills/code-standards/rust"
SKILL = RUST / "SKILL.md"


def text(path):
    return path.read_text(encoding="utf-8")


def flat(path):
    return " ".join(text(path).split())


def all_markdown():
    return "\n".join(text(p) for p in sorted(RUST.rglob("*.md")))


class AxumTests(unittest.TestCase):
    def test_routes_use_braces(self):
        live = "\n".join(
            line for line in all_markdown().splitlines() if "❌" not in line
        )
        self.assertNotRegex(live, r'\.route\("[^"]*/:\w+')
        self.assertRegex(all_markdown(), r'\.route\("[^"]*/\{\w+\}')

    def test_router_examples_import_routing(self):
        fences = re.findall(r"```rust\n(.*?)```", all_markdown(), re.S)
        for block in fences:
            if re.search(r"\b(get|post)\(", block) and ".route(" in block:
                with self.subTest(block=block[:60]):
                    self.assertRegex(block, r"routing::(\{[^}]*\bget\b|get\b)")
                    if re.search(r"\bpost\(", block):
                        self.assertRegex(block, r"routing::(\{[^}]*\bpost\b|post\b)")

    def test_colon_syntax_warning(self):
        self.assertRegex(flat(SKILL), r"(?i)`/:id`[^.]*panic")


class PanicPolicyTests(unittest.TestCase):
    def test_no_unwrap_justified_by_safety_comment(self):
        self.assertNotRegex(text(SKILL), r"// SAFETY:[^\n]*\n[^\n]*\.unwrap\(\)")

    def test_tests_may_unwrap(self):
        self.assertNotIn("`unwrap()` in production or test code", text(SKILL))

    def test_expect_is_not_denied_while_recommended(self):
        self.assertNotRegex(
            text(SKILL),
            r"clippy::expect_used,?\s*//[^\n]*\n|expect_used\s*=\s*\"deny\"",
        )


class LintConfigTests(unittest.TestCase):
    def test_lints_in_cargo_toml_not_source(self):
        skill = text(SKILL)
        self.assertNotIn("#![deny(\n    clippy::all,\n    clippy::pedantic", skill)
        self.assertIn("[workspace.lints.clippy]", skill)
        self.assertRegex(skill, r'pedantic\s*=\s*\{\s*level\s*=\s*"warn"')
        self.assertIn("#[expect(", skill)


class VersionTests(unittest.TestCase):
    def test_msrv_guidance(self):
        skill = flat(SKILL)
        self.assertIn("rust-version", skill)
        self.assertIn("rust-toolchain.toml", skill)
        self.assertRegex(skill, r"(?i)detect[^.]*(edition|MSRV|rust-version)")

    def test_resolver_three_with_edition_2024(self):
        self.assertNotIn('resolver = "2"', text(SKILL))
        self.assertIn('resolver = "3"', text(SKILL))

    def test_ci_lints_all_targets_and_locked(self):
        skill = text(SKILL)
        self.assertIn("cargo clippy --workspace --all-targets --locked", skill)
        self.assertIn("cargo test --workspace --locked", skill)


class ExampleTests(unittest.TestCase):
    def test_async_trait_choice_explained(self):
        self.assertRegex(flat(SKILL), r"(?i)native `async fn` in traits.{0,300}dyn")

    def test_query_as_lists_columns(self):
        self.assertNotRegex(all_markdown(), r'query_as!\([^)]*"SELECT \*')


class EvalTests(unittest.TestCase):
    def test_evals_cover_risky_areas(self):
        evals = json.loads(text(RUST / "evals/evals.json"))["evals"]
        prompts = " ".join(e["prompt"] for e in evals).lower()
        for topic in ("unwrap", "await", "unsafe", "axum"):
            with self.subTest(topic=topic):
                self.assertIn(topic, prompts)
        keys = {e["id"]: e["expected_output"] for e in evals}
        self.assertNotIn(
            "expect(", keys[4], "eval 4 has no invariant to justify expect"
        )
        self.assertNotIn(
            "no allocation", keys[6], "the skill teaches no real-time rules"
        )
        ids = [e["id"] for e in evals]
        self.assertEqual(len(ids), len(set(ids)))


if __name__ == "__main__":
    unittest.main()
