"""Tests for hooks/zeno-evidence-stop.sh (FEAT-runtime-enforcement, STORY-enforcement-hooks).

A Stop hook: in a repo with `.zeno/docs/`, it blocks the stop once when a card changed during
this session says Status testing/closed but its Proof has no evidence record. It never blocks
twice in a row (stop_hook_active), outside zeno repos, or on cards untouched this session.
"""

import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / "hooks" / "zeno-evidence-stop.sh"

EVIDENCE = """### E-1
- Claim: works
- Required: yes
- Kind: check
- Result: pass
- Evidence: test output
"""


def bash():
    found = shutil.which("bash")
    if found is None:
        return None
    probe = subprocess.run([found, "-c", "exit 0"], capture_output=True, check=False)
    return found if probe.returncode == 0 else None


def card(status, proof=""):
    return (
        f"# Story: x\n\n**Status:** {status}\n**Owner:** zeno\n\n## Scope\nx\n\n"
        f"## Proof\n{proof}\n## Decisions\n\n## Outcome\n"
    )


class EvidenceStopTests(unittest.TestCase):
    def setUp(self):
        if bash() is None:
            self.skipTest("no working bash")
        self.repo = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.repo)
        for kind in ("stories", "features", "tasks", "archive/stories"):
            (self.repo / ".zeno/docs" / kind).mkdir(parents=True)
        self.transcript = self.repo / "transcript.jsonl"
        started = time.strftime(
            "%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - 600)
        )
        self.transcript.write_text(json.dumps({"timestamp": started}) + "\n")

    def write(self, rel, text, age=0):
        path = self.repo / ".zeno/docs" / rel
        path.write_text(text)
        if age:
            past = time.time() - age
            os.utime(path, (past, past))
        return path

    def run_hook(self, cwd=None, active=False, raw=None):
        payload = (
            raw
            if raw is not None
            else json.dumps(
                {
                    "session_id": "s1",
                    "transcript_path": str(self.transcript),
                    "cwd": str(cwd or self.repo / "src"),
                    "stop_hook_active": active,
                }
            )
        )
        (self.repo / "src").mkdir(exist_ok=True)
        result = subprocess.run(
            [bash(), str(HOOK)],
            input=payload.encode(),
            capture_output=True,
            check=False,
            env=dict(os.environ, HOME=str(self.repo / "home")),
        )
        out = result.stdout.decode().strip()
        return result.returncode, (json.loads(out) if out else None)

    def test_blocks_testing_card_without_evidence(self):
        self.write("stories/STORY-a.md", card("testing"))
        code, out = self.run_hook()
        self.assertEqual(code, 0)
        self.assertEqual(out["decision"], "block")
        self.assertIn("STORY-a", out["reason"])
        self.assertIn("zeno-evidence", out["reason"])

    def test_blocks_closed_task_without_evidence(self):
        self.write("tasks/TASK-b.md", card("closed"))
        self.assertEqual(self.run_hook()[1]["decision"], "block")

    def test_allows_when_evidence_recorded(self):
        self.write("stories/STORY-a.md", card("testing", EVIDENCE))
        self.assertEqual(self.run_hook(), (0, None))

    def test_result_must_belong_to_an_evidence_record(self):
        for proof in (
            "### E-1\n- Result: \n",
            "### E-1\n### Notes\n- Result: pass\n",
        ):
            with self.subTest(proof=proof):
                self.write("stories/STORY-a.md", card("testing", proof))
                self.assertEqual(self.run_hook()[1]["decision"], "block")

    def test_fenced_examples_are_not_evidence(self):
        for fence in ("```", "~~~"):
            with self.subTest(fence=fence):
                proof = f"{fence}markdown\n{EVIDENCE}{fence}\n"
                self.write("stories/STORY-a.md", card("testing", proof))
                self.assertEqual(self.run_hook()[1]["decision"], "block")

    def test_linked_card_directory_is_ignored(self):
        self.write("archive/stories/STORY-done.md", card("closed"))
        docs = self.repo / ".zeno/docs"
        (docs / "stories").rmdir()
        try:
            (docs / "stories").symlink_to(
                docs / "archive/stories", target_is_directory=True
            )
        except (OSError, NotImplementedError):
            self.skipTest("directory symlinks unavailable")
        self.assertEqual(self.run_hook(), (0, None))

    def test_unreadable_card_does_not_hide_other_missing_evidence(self):
        broken = self.repo / ".zeno/docs/stories/STORY-a.md"
        broken.write_bytes(b"\xff")
        self.write("stories/STORY-b.md", card("testing"))
        self.assertIn("STORY-b", self.run_hook()[1]["reason"])

    def test_allows_development_and_backlog_cards(self):
        self.write("stories/STORY-a.md", card("development"))
        self.write("stories/STORY-b.md", card("backlog"))
        self.assertEqual(self.run_hook(), (0, None))

    def test_ignores_cards_untouched_this_session_and_archive(self):
        self.write("stories/STORY-old.md", card("testing"), age=86400)
        self.write("archive/stories/STORY-done.md", card("closed"))
        self.assertEqual(self.run_hook(), (0, None))

    def test_blocks_each_card_version_once(self):
        path = self.write("stories/STORY-a.md", card("testing"))
        self.assertEqual(self.run_hook()[1]["decision"], "block")
        self.assertEqual(
            self.run_hook(), (0, None)
        )  # next turn, card unchanged: no nag
        later = time.time() + 5
        os.utime(path, (later, later))  # edited again, still without evidence
        self.assertEqual(self.run_hook()[1]["decision"], "block")

    def test_never_blocks_twice(self):
        self.write("stories/STORY-a.md", card("testing"))
        self.assertEqual(self.run_hook(active=True), (0, None))

    def test_outside_a_zeno_repo(self):
        elsewhere = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, elsewhere)
        self.write("stories/STORY-a.md", card("testing"))
        self.assertEqual(self.run_hook(cwd=elsewhere), (0, None))

    def test_nested_git_repository_does_not_inherit_parent_cards(self):
        self.write("stories/STORY-parent.md", card("testing"))
        nested = self.repo / "nested"
        (nested / ".git").mkdir(parents=True)
        (nested / "src").mkdir()
        self.assertEqual(self.run_hook(cwd=nested / "src"), (0, None))

    def test_bad_input_fails_open(self):
        self.write("stories/STORY-a.md", card("testing"))
        for raw in ("", "not json", "[]"):
            with self.subTest(raw=raw):
                self.assertEqual(self.run_hook(raw=raw), (0, None))

    def test_missing_transcript_falls_back_to_recent_window(self):
        self.transcript.unlink()
        self.write("stories/STORY-a.md", card("testing"))
        self.write("stories/STORY-old.md", card("testing"), age=2 * 86400)
        code, out = self.run_hook()
        self.assertIn("STORY-a", out["reason"])
        self.assertNotIn("STORY-old", out["reason"])


if __name__ == "__main__":
    unittest.main()
