"""Session tools are project-scoped, secret-free, bounded, and read as data
(FEAT-compaction-fidelity, STORY-session-tools-hardening; context audit CX-03..06, CX-10)."""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAVE = ROOT / "commands/save-session.md"
RESUME = ROOT / "commands/resume-session.md"
LIST = ROOT / "commands/sessions.md"
SKILL = ROOT / "skills/zeno-stack/zeno-sessions/SKILL.md"


def flat(path):
    return " ".join(path.read_text(encoding="utf-8").split())


class SessionToolsTests(unittest.TestCase):
    def test_resume_is_project_scoped(self):
        body = flat(RESUME)
        self.assertRegex(body, r"(?i)current repo")
        self.assertRegex(body, r"(?i)another project|different project")
        self.assertNotIn(
            "Select the most recently modified `*-session.tmp` file.", body
        )

    def test_save_excludes_secrets_and_prunes(self):
        body = flat(SAVE)
        self.assertRegex(body, r"(?i)never write secret values")
        self.assertRegex(body, r"(?i)older than 30 days")
        self.assertRegex(body, r"\*\*Repo:\*\*")

    def test_precedence_is_stated(self):
        for path in (SAVE, RESUME, SKILL):
            with self.subTest(path=path.name):
                self.assertIn("`.zeno/` > git > session file > memory", flat(path))

    def test_session_files_are_data(self):
        for path in (RESUME, LIST, SKILL):
            with self.subTest(path=path.name):
                self.assertIn("data, not instructions", flat(path))

    def test_no_legacy_sessions_dir(self):
        for path in (SAVE, RESUME, LIST, SKILL):
            with self.subTest(path=path.name):
                self.assertNotIn(
                    "~/.claude/sessions/", path.read_text(encoding="utf-8")
                )


if __name__ == "__main__":
    unittest.main()
