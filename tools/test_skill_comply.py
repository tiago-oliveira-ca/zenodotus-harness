"""Tests for zeno-skill-comply's grader scripts: extract-trace.py and check-order.py."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = (
    Path(__file__).resolve().parent.parent
    / "skills"
    / "zeno-stack"
    / "zeno-skill-comply"
    / "scripts"
)
EXTRACT = SCRIPTS / "extract-trace.py"
CHECK = SCRIPTS / "check-order.py"


def run(script, *args, stdin=""):
    """Run a grader script; return (exit code, stdout, stderr)."""
    result = subprocess.run(
        [sys.executable, str(script), *args],
        input=stdin,
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode, result.stdout, result.stderr


def tool_use(name, **inp):
    """One Claude transcript line holding a single tool_use block."""
    block = {"type": "tool_use", "name": name, "input": inp}
    return json.dumps({"message": {"role": "assistant", "content": [block]}})


TRACE = {
    "calls": [
        {"n": 1, "name": "Skill", "detail": "skill=zeno", "input": {}},
        {"n": 2, "name": "Edit", "detail": "file_path=a.py", "input": {}},
    ]
}


class CheckOrderTests(unittest.TestCase):
    def check(self, *rules, trace=None):
        stdin = json.dumps(TRACE if trace is None else trace)
        return run(CHECK, *rules, stdin=stdin)

    def test_ordered_rule_passes(self):
        code, out, _ = self.check("Skill=zeno:Edit")
        self.assertEqual(code, 0)
        self.assertIn("[PASS]", out)

    def test_reversed_rule_fails(self):
        code, out, _ = self.check("Edit:Skill=zeno")
        self.assertEqual(code, 1)
        self.assertIn("[FAIL]", out)

    def test_rule_without_separator_is_a_usage_error(self):
        code, out, err = self.check("Skill=zeno Edit")
        self.assertEqual(code, 2, out + err)
        self.assertNotIn("all satisfied rules passed", out)

    def test_empty_before_side_is_a_usage_error(self):
        code, out, err = self.check(":Edit")
        self.assertEqual(code, 2, out + err)
        self.assertNotIn("[PASS]", out)

    def test_empty_after_side_is_a_usage_error(self):
        code, out, err = self.check("Skill=zeno:")
        self.assertEqual(code, 2, out + err)

    def test_empty_needle_is_a_usage_error(self):
        for rule in ("Bash~:Edit", "Skill=zeno:Edit=", "Bash= :Edit"):
            with self.subTest(rule=rule):
                code, out, err = self.check(rule)
                self.assertEqual(code, 2, out + err)

    def test_one_bad_rule_rejects_the_whole_run(self):
        code, out, _ = self.check("Skill=zeno:Edit", "oops")
        self.assertEqual(code, 2)
        self.assertNotIn("[PASS]", out)

    def test_list_shaped_trace_is_accepted(self):
        code, out, err = self.check("Read:Edit", trace=TRACE["calls"])
        self.assertEqual(code, 1, err)
        self.assertIn("[FAIL]", out)
        self.assertNotIn("Traceback", err)


class ExtractTraceTests(unittest.TestCase):
    def extract(self, lines):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "t.jsonl"
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            return run(EXTRACT, "--transcript", str(path), "--json", "--host", "claude")

    def test_tool_use_lines_become_calls(self):
        code, out, err = self.extract([tool_use("Edit", file_path="a.py")])
        self.assertEqual(code, 0, err)
        calls = json.loads(out)["calls"]
        self.assertEqual([c["name"] for c in calls], ["Edit"])

    def test_non_object_lines_are_skipped(self):
        lines = [
            "[1, 2]",
            '"str"',
            '{"message": "text"}',
            '{"message": {"content": "text"}}',
            "not json",
            tool_use("Read", file_path="b.py"),
        ]
        code, out, err = self.extract(lines)
        self.assertEqual(code, 0, err)
        self.assertEqual([c["name"] for c in json.loads(out)["calls"]], ["Read"])

    def test_host_auto_detection_survives_odd_first_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "t.jsonl"
            lines = ["[1, 2]", '"str"', tool_use("Edit", file_path="a.py")]
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            code, out, err = run(EXTRACT, "--transcript", str(path), "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["host"], "claude")

    def test_codex_non_object_payloads_are_skipped(self):
        item = {
            "type": "CommandExecution",
            "command": ["/bin/zsh", "-lc", "ls"],
            "cwd": "/x",
        }
        good = {
            "type": "event_msg",
            "payload": {"type": "item_completed", "item": item},
        }
        lines = [
            '{"type": "session_meta", "payload": {"cwd": "/x"}}',
            "[1]",
            '{"type": "event_msg", "payload": "x"}',
            '{"type": "event_msg", "payload": {"type": "item_completed", "item": 3}}',
            json.dumps(good),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rollout.jsonl"
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            code, out, err = run(
                EXTRACT, "--transcript", str(path), "--json", "--host", "codex"
            )
        self.assertEqual(code, 0, err)
        calls = json.loads(out)["calls"]
        self.assertEqual([c["name"] for c in calls], ["CommandExecution"])


if __name__ == "__main__":
    unittest.main()
