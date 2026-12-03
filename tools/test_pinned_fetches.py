"""Skills must not fetch third-party code at a floating version (audit SEC-02, SEC-03)."""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GRAPHIFY = ROOT / "skills" / "graphify"
SCAN = ROOT / "skills" / "zeno-stack" / "zeno-security-scan" / "SKILL.md"
COMMANDS = ROOT / "commands"


def skill_text(path):
    """All markdown under a skill directory, or one file."""
    files = sorted(path.rglob("*.md")) if path.is_dir() else [path]
    return "\n".join(f.read_text(encoding="utf-8") for f in files)


class PinnedFetchTests(unittest.TestCase):
    def test_graphify_uses_owned_engine(self):
        text = skill_text(GRAPHIFY)
        self.assertNotIn("graphifyy", text)
        self.assertNotIn("uv tool", text)
        self.assertIn("scripts/code_graph.py", text)

    def test_security_scan_uses_owned_scanner(self):
        text = SCAN.read_text(encoding="utf-8") + skill_text(COMMANDS)
        self.assertNotIn("ecc-agentshield", text)
        self.assertIn("scripts/scan.py", text)


if __name__ == "__main__":
    unittest.main()
