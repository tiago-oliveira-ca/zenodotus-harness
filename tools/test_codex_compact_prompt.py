"""The Codex compaction prompt is added to config.toml safely (STORY-codex-compact-prompt)."""

import hashlib
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import tomllib

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tools/codex/compact_prompt.py"
PROMPT = ROOT / "tools/codex/compact-prompt.md"
HOOK = ROOT / "hooks/zeno-precompact.sh"
USER_CONFIG = """# my settings
model = "gpt-x"

[features]
memories = true

[profiles.work]
compact_prompt = "work only"
"""


class CompactPromptTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.config = self.home / "config.toml"

    def run_script(self):
        return subprocess.run(
            [sys.executable, str(SCRIPT), str(self.config), "20260101T000000Z"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        ).stdout

    def put(self, text):
        self.config.write_bytes(text.encode("utf-8"))

    def backups(self):
        return sorted(self.home.glob("config.toml.bak-*"))

    def parsed(self):
        return tomllib.loads(self.config.read_bytes().decode("utf-8"))

    def test_block_is_added_and_nothing_else_changes(self):
        self.put(USER_CONFIG)
        self.run_script()
        data = self.parsed()
        self.assertEqual(
            data.pop("compact_prompt").strip(),
            PROMPT.read_text(encoding="utf-8").strip(),
        )
        self.assertEqual(data, tomllib.loads(USER_CONFIG))
        self.assertTrue(self.config.read_text(encoding="utf-8").endswith(USER_CONFIG))
        self.assertEqual(self.backups()[0].read_bytes(), USER_CONFIG.encode())

    def test_second_run_changes_nothing(self):
        self.put(USER_CONFIG)
        self.run_script()
        first = self.config.read_bytes()
        self.run_script()
        self.assertEqual(self.config.read_bytes(), first)
        self.assertEqual(len(self.backups()), 1)

    def block_for(self, prompt):
        digest = hashlib.sha256(prompt.encode()).hexdigest()
        return (
            "# >>> zenodotus compact prompt\n"
            f"# sha256: {digest}\n"
            f"compact_prompt = '''\n{prompt}'''\n"
            "# <<< zenodotus compact prompt\n"
        )

    def test_an_old_unedited_block_is_replaced(self):
        self.put(self.block_for("old text") + USER_CONFIG)
        self.run_script()
        self.assertNotIn("old text", self.parsed()["compact_prompt"])
        self.assertTrue(self.config.read_text(encoding="utf-8").endswith(USER_CONFIG))

    def test_an_edited_block_is_left_alone(self):
        for old in (
            self.block_for("old text").replace("old text", "my text"),
            self.block_for("old text").replace("# sha256", "# note"),
            self.block_for("old text").replace(
                "compact_prompt =", "model = 'm'\ncompact_prompt ="
            ),
        ):
            with self.subTest(old=old):
                self.put(old + USER_CONFIG)
                before = self.config.read_bytes()
                self.assertIn("left alone", self.run_script())
                self.assertEqual(self.config.read_bytes(), before)

    def test_nan_does_not_block_it(self):
        self.put("x = nan\n" + USER_CONFIG)
        self.run_script()
        self.assertIn("compact_prompt", self.parsed())

    def test_an_existing_backup_is_not_overwritten(self):
        self.put(USER_CONFIG)
        taken = self.home / "config.toml.bak-20260101T000000Z"
        taken.write_text("precious", encoding="utf-8")
        self.run_script()
        self.assertEqual(taken.read_text(encoding="utf-8"), "precious")
        self.assertEqual(len(self.backups()), 2)

    def test_deep_nesting_is_left_alone(self):
        self.put("a = " + "[" * 100000)
        self.assertIn("left alone", self.run_script())

    @unittest.skipIf(
        os.name == "nt" or not hasattr(os, "geteuid") or os.geteuid() == 0,
        "POSIX modes",
    )
    def test_unwritable_places_are_skipped_without_failing(self):
        self.put(USER_CONFIG)
        self.config.chmod(0o444)
        self.assertIn("left alone", self.run_script())
        self.config.chmod(0o644)
        self.home.chmod(0o555)
        try:
            self.assertIn("left alone", self.run_script())
        finally:
            self.home.chmod(0o755)
        self.assertEqual(self.config.read_text(encoding="utf-8"), USER_CONFIG)
        self.config.unlink()
        self.config.symlink_to(self.home / "none" / "config.toml")
        self.assertIn("left alone", self.run_script())

    def test_missing_config_is_created(self):
        self.run_script()
        self.assertEqual(list(self.parsed()), ["compact_prompt"])

    def test_user_prompts_are_never_replaced(self):
        for key in (
            'compact_prompt = "mine"',
            'experimental_compact_prompt_file = "/x/y.md"',
        ):
            with self.subTest(key=key):
                self.put(key + "\n" + USER_CONFIG)
                before = self.config.read_bytes()
                self.run_script()
                self.assertEqual(self.config.read_bytes(), before)
                self.assertEqual(self.backups(), [])

    def test_our_block_yields_to_a_prompt_file_the_user_adds_later(self):
        self.put(USER_CONFIG)
        self.run_script()
        mine = 'experimental_compact_prompt_file = "/x/y.md"\n' + USER_CONFIG
        block = self.config.read_text(encoding="utf-8")[: -len(USER_CONFIG)]
        self.put(block + mine)
        self.run_script()
        self.assertEqual(self.config.read_text(encoding="utf-8"), mine)

    def test_unreadable_config_is_left_alone(self):
        for raw in (
            b"model = \n",
            b"\xff\xfe not text",
            b"# >>> zenodotus compact prompt\nmodel = 1\n",
        ):
            with self.subTest(raw=raw):
                self.config.write_bytes(raw)
                self.assertIn("left alone", self.run_script())
                self.assertEqual(self.config.read_bytes(), raw)
                self.assertEqual(self.backups(), [])

    def test_crlf_is_kept(self):
        text = USER_CONFIG.replace("\n", "\r\n")
        self.put(text)
        self.run_script()
        self.assertTrue(self.config.read_bytes().endswith(text.encode()))
        self.parsed()

    @unittest.skipIf(os.name == "nt", "POSIX modes and symlinks")
    def test_mode_and_symlink_are_kept(self):
        real = self.home / "dotfiles.toml"
        real.write_text(USER_CONFIG, encoding="utf-8")
        real.chmod(0o600)
        self.config.symlink_to(real)
        self.run_script()
        self.assertTrue(self.config.is_symlink())
        self.assertIn("compact_prompt", tomllib.loads(real.read_text(encoding="utf-8")))
        self.assertEqual(stat.S_IMODE(real.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.backups()[0].stat().st_mode), 0o600)

    def test_prompt_carries_the_hook_rubric(self):
        hook = HOOK.read_text(encoding="utf-8")
        rubric = hook.split("RUBRIC='", 1)[1].split("'\n\nPAYLOAD", 1)[0]
        rubric = rubric.replace("'\"'\"'", "'").replace("CLAUDE.md", "AGENTS.md")
        prompt = PROMPT.read_text(encoding="utf-8")
        for line in rubric.splitlines():
            with self.subTest(line=line[:40]):
                self.assertIn(line, prompt)
        self.assertNotIn("'''", prompt)

    def test_installer_runs_it(self):
        self.assertIn(
            "tools/codex/compact_prompt.py",
            (ROOT / "install-codex.sh").read_text(encoding="utf-8"),
        )


if __name__ == "__main__":
    unittest.main()
