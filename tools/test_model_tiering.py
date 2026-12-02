"""Tests for STORY-model-tiering (FEAT-runtime-enforcement).

Two read-only Haiku agents take over cheap repository mapping; the advisor pairing and worktree
isolation are documented as per-project choices; the installer never sets a model.
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AGENTS = ROOT / "agents"
NEW = ("zeno-repo-map", "zeno-call-sites")


def text(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def frontmatter(body):
    return body.split("\n---\n", 1)[0]


def prompt_defense(body):
    match = re.search(r"## Prompt Defense Baseline\n(.*?)\n\n#", body, re.S)
    return match.group(1) if match else None


class HaikuAgentTests(unittest.TestCase):
    def test_agents_are_haiku_and_read_only(self):
        for name in NEW:
            with self.subTest(agent=name):
                front = frontmatter(text(f"agents/{name}.md"))
                self.assertIn(f"name: {name}", front)
                self.assertRegex(front, r"(?m)^model: haiku$")
                self.assertRegex(front, r"(?m)^tools: \[Read, Grep, Glob\]$")

    def test_contract_and_shared_baseline(self):
        baseline = prompt_defense(text("agents/zeno-comment-analyzer.md"))
        for name in NEW:
            with self.subTest(agent=name):
                body = text(f"agents/{name}.md")
                self.assertEqual(prompt_defense(body), baseline)
                for field in (
                    "**Identity**",
                    "**Non-responsibilities**",
                    "**Decision authority** — Advisor",
                    "**Handoff rules**",
                    "**Proof criteria**",
                ):
                    self.assertIn(field, body)

    def test_boundaries_with_existing_mapping_tools(self):
        for name in NEW:
            with self.subTest(agent=name):
                body = text(f"agents/{name}.md")
                self.assertIn("graphify", body)
                self.assertIn("/update-codemaps", body)

    def test_registry_and_inventory(self):
        registry = text("agents/REGISTRY.md")
        for name in NEW:
            self.assertEqual(registry.count(f"| `{name}` | Advisor |"), 1, name)
        count = len([p for p in AGENTS.glob("zeno-*.md")])
        self.assertEqual(count, 26)
        self.assertIn("| `~/.claude/agents/` | 26 |", text("CLAUDE.md"))
        self.assertIn("**26 agents**", text("README.md"))


class GuidanceTests(unittest.TestCase):
    def test_model_route_documents_advisor_per_project(self):
        route = " ".join(text("commands/model-route.md").split())
        self.assertIn("advisorModel", route)
        self.assertRegex(route, r"(?i)at or above")
        self.assertRegex(route, r"\.claude/settings\.json")
        self.assertIn("zeno-repo-map", route)

    def test_zeno_points_to_map_agents(self):
        zeno = text("skills/zeno/SKILL.md")
        self.assertIn("zeno-repo-map", zeno)
        self.assertIn("zeno-call-sites", zeno)

    def test_worktree_isolation_scoped_to_parallel_experiments(self):
        route = " ".join(text("commands/model-route.md").split())
        self.assertRegex(route, r"isolation: worktree.{0,300}parallel")
        for path in AGENTS.glob("zeno-*.md"):
            with self.subTest(agent=path.name):
                self.assertNotIn(
                    "isolation:", frontmatter(path.read_text(encoding="utf-8"))
                )

    def test_installer_never_sets_a_model(self):
        install = text("install.sh")
        self.assertNotRegex(install, r"data\[\"(model|advisorModel)\"\]\s*=")
        self.assertNotRegex(install, r"setdefault\(\"(model|advisorModel)\"")


if __name__ == "__main__":
    unittest.main()
