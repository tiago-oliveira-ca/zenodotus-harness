"""Tests for hooks/zeno-statusline.sh (FEAT-runtime-enforcement, STORY-failure-tracking).

An opt-in Claude Code status line: model, session cost, context use, and this session's
failure count from the failure tracker's state file.
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "hooks" / "zeno-statusline.sh"


def bash():
    found = shutil.which("bash")
    if found is None:
        return None
    probe = subprocess.run([found, "-c", "exit 0"], capture_output=True, check=False)
    return found if probe.returncode == 0 else None


SAMPLE = {
    "session_id": "abc-123",
    "model": {"id": "claude-sonnet-5-5", "display_name": "Sonnet 5.5"},
    "cost": {"total_cost_usd": 1.2345},
    "context_window": {"used_percentage": 42.6},
}


@unittest.skipIf(bash() is None, "no working bash")
class StatusLineTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home)

    def render(self, payload):
        raw = payload if isinstance(payload, str) else json.dumps(payload)
        result = subprocess.run(
            [bash(), str(SCRIPT)],
            input=raw.encode(),
            capture_output=True,
            check=False,
            env=dict(os.environ, HOME=str(self.home)),
        )
        return result.returncode, result.stdout.decode().strip()

    def test_renders_model_cost_and_context(self):
        code, out = self.render(SAMPLE)
        self.assertEqual(code, 0)
        self.assertIn("Sonnet 5.5", out)
        self.assertIn("$1.23", out)
        self.assertIn("ctx 43%", out)
        self.assertNotIn("fail", out)

    def test_shows_this_sessions_failures(self):
        state = self.home / ".claude/metrics/failures"
        state.mkdir(parents=True)
        (state / "abc-123.json").write_text(json.dumps({"f1": 3, "f2": 1}))
        (state / "other.json").write_text(json.dumps({"f9": 7}))
        code, out = self.render(SAMPLE)
        self.assertIn("fails 4", out)
        self.assertIn("max x3", out)

    def test_missing_fields_and_bad_input_still_print(self):
        for payload in ({}, "not json", ""):
            with self.subTest(payload=payload):
                code, out = self.render(payload)
                self.assertEqual(code, 0)
                self.assertTrue(out)


if __name__ == "__main__":
    unittest.main()
