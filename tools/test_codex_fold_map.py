"""Every agent and command reaches the Codex target (STORY-codex-map-agents)."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import tomllib

ROOT = Path(__file__).resolve().parent.parent


class CodexFoldMapTests(unittest.TestCase):
    def test_every_agent_and_command_is_mapped_or_excluded(self):
        fold_map = tomllib.loads(
            (ROOT / "tools/codex/fold-map.toml").read_text(encoding="utf-8")
        )
        excluded = {e["path"] for e in fold_map["excluded"] if "path" in e}
        for kind in ("agents", "commands"):
            mapped = {f"{kind}/{e['name']}.md" for e in fold_map[kind]}
            files = {f"{kind}/{p.name}" for p in (ROOT / kind).glob("*.md")}
            self.assertEqual(files - mapped - excluded, set())

    def test_map_agents_reach_the_generated_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "gen"
            subprocess.run(
                [sys.executable, "tools/codex/build_codex.py", "--out", str(out)],
                cwd=ROOT,
                check=True,
                capture_output=True,
            )
            for target, agent in (
                ("zeno-stack/zeno-codebase-onboarding/SKILL.md", "zeno-repo-map"),
                ("zeno/references/impact-analysis.md", "zeno-call-sites"),
            ):
                body = (out / "skills" / target).read_text(encoding="utf-8")
                self.assertIn(f"(folded from {agent})", body)


if __name__ == "__main__":
    unittest.main()
