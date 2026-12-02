"""Tests for hooks/zeno-failure-tracker.sh (FEAT-runtime-enforcement, STORY-failure-tracking).

PostToolUse / PostToolUseFailure on Bash: counts identical failures per session, injects an
escalation on the third, and logs one line per Bash call without arguments or output.
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / "hooks" / "zeno-failure-tracker.sh"


def bash():
    found = shutil.which("bash")
    if found is None:
        return None
    probe = subprocess.run([found, "-c", "exit 0"], capture_output=True, check=False)
    return found if probe.returncode == 0 else None


def failure(command, error, session="s1"):
    return {
        "session_id": session,
        "cwd": "/repo",
        "hook_event_name": "PostToolUseFailure",
        "tool_name": "Bash",
        "tool_input": {"command": command},
        "error": error,
    }


def success(command, session="s1"):
    return {
        "session_id": session,
        "cwd": "/repo",
        "hook_event_name": "PostToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": command},
        "tool_response": {"stdout": "ok", "stderr": "", "interrupted": False},
    }


@unittest.skipIf(bash() is None, "no working bash")
class FailureTrackerTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home)

    def run_hook(self, payload):
        raw = payload if isinstance(payload, str) else json.dumps(payload)
        result = subprocess.run(
            [bash(), str(HOOK)],
            input=raw.encode(),
            capture_output=True,
            check=False,
            env=dict(os.environ, HOME=str(self.home)),
        )
        out = result.stdout.decode().strip()
        return result.returncode, (json.loads(out) if out else None)

    def events(self):
        path = self.home / ".claude/metrics/events.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()]

    def test_third_identical_failure_escalates(self):
        err = "Exit code 1\nError: Cannot find module 'express' at /repo/src/app.js:12"
        self.assertEqual(self.run_hook(failure("npm test", err)), (0, None))
        # line numbers and paths differ, the failure is the same
        err2 = "Exit code 1\nError: Cannot find module 'express' at /repo/lib/x.js:40"
        self.assertEqual(
            self.run_hook(failure("npm test -- --watch=false", err2)), (0, None)
        )
        code, out = self.run_hook(failure("npm test", err))
        self.assertEqual(code, 0)
        context = out["hookSpecificOutput"]
        self.assertEqual(context["hookEventName"], "PostToolUseFailure")
        self.assertIn("zeno-debug", context["additionalContext"])
        self.assertIn("3", context["additionalContext"])

    def test_different_failures_and_sessions_count_separately(self):
        for _ in range(2):
            self.run_hook(failure("npm test", "Exit code 1\nError: A"))
            self.run_hook(failure("npm test", "Exit code 1\nError: B"))
            self.run_hook(failure("npm test", "Exit code 1\nError: A", session="s2"))
        self.assertEqual(
            self.run_hook(failure("pytest", "Exit code 2\nboom")), (0, None)
        )
        state = json.loads((self.home / ".claude/metrics/failures/s1.json").read_text())
        self.assertEqual(sorted(state.values()), [1, 2, 2])

    def test_events_log_has_no_arguments_or_output(self):
        self.run_hook(success("curl -H 'Authorization: Bearer sk-SECRET' https://x"))
        self.run_hook(
            failure("psql postgres://u:pw@h/db", "Exit code 2\nFATAL: password pw")
        )
        lines = self.events()
        self.assertEqual(len(lines), 2)
        self.assertEqual([e["head"] for e in lines], ["curl", "psql"])
        self.assertEqual([e["failed"] for e in lines], [False, True])
        self.assertEqual(lines[1]["exit"], 2)
        blob = json.dumps(lines)
        for secret in ("sk-SECRET", "Bearer", "pw@h", "password"):
            self.assertNotIn(secret, blob)

    def test_never_blocks_and_ignores_other_tools(self):
        for payload in (
            "",
            "not json",
            "[]",
            {"tool_name": "Read", "hook_event_name": "PostToolUse"},
        ):
            with self.subTest(payload=payload):
                self.assertEqual(self.run_hook(payload), (0, None))

    def test_unwritable_home_still_exits_zero(self):
        (self.home / ".claude").write_text("not a directory")
        self.assertEqual(
            self.run_hook(failure("npm test", "Exit code 1\nx")), (0, None)
        )


if __name__ == "__main__":
    unittest.main()
