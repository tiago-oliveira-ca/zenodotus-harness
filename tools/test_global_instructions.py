"""The installed global instruction files must not carry this checkout's local rules.

CLAUDE.md and AGENTS.md are copied to ~/.claude/CLAUDE.md and ~/.codex/AGENTS.md, so they apply
in every repo. A rule naming a local companion repo belongs in the repo-local .claude/CLAUDE.md.
"""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class GlobalInstructionTests(unittest.TestCase):
    def test_no_companion_rule_in_installed_files(self):
        for name in ("CLAUDE.md", "AGENTS.md"):
            with self.subTest(file=name):
                text = (ROOT / name).read_text(encoding="utf-8")
                self.assertNotIn("zenodotus-harness", text)
                self.assertNotIn("## Companion repository", text)


if __name__ == "__main__":
    unittest.main()
