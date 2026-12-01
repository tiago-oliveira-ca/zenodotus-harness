"""Tests for hooks/zeno-advisor-guard.sh and its wiring (audit SEC-05).

The guard is a PreToolUse hook on Bash for read-only (Advisor) agents: it blocks commands
that change git state or delete files, and allows everything else.
"""

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GUARD = ROOT / "hooks" / "zeno-advisor-guard.sh"
AGENTS = ROOT / "agents"

BLOCKED = [
    "git switch main",
    "git checkout -b x",
    "git checkout -- file.py",
    "git stash",
    "git stash push -m wip",
    "git reset --hard HEAD~1",
    "git clean -fd",
    "git commit -m x",
    "git push origin main",
    "git rebase main",
    "git merge feature",
    "git cherry-pick abc123",
    "git restore file.py",
    "git am patch.mbox",
    "git apply fix.diff",
    "git tag v1",
    "git branch -D old",
    "git branch -m new",
    "git worktree add ../x",
    "git -C /repo switch main",
    "git -c core.pager=cat commit -m x",
    "pytest -q && git stash",
    "cd repo; git checkout main",
    "rm -rf build",
    "ls | xargs rm",
    "git status\ngit stash",
    "timeout 5 git stash",
    "sudo -u bob git stash",
    "exec git commit -m x",
    "git reflog expire --all",
    "mv a.py b.py",
    "find . -name '*.pyc' -delete",
    "truncate -s 0 log.txt",
    "bash -c 'git stash'",
    'sh -c "git reset --hard"',
]

ALLOWED = [
    "git status --short",
    "git diff --stat",
    "git log --oneline -5",
    "git show HEAD",
    "git branch",
    "git branch --show-current",
    "git stash list",
    "git stash show -p",
    "python3 -m pytest -q",
    "ruff check . && mypy src",
    "grep -rn 'git commit' docs",
    "echo 'do not rm this'",
    "git config user.name",
    "git config --get remote.origin.url",
    "git reflog -5",
    "find . -name '*.py' -newer x",
    "bash -c 'pytest -q'",
    "timeout 60 pytest -q",
]


def bash():
    found = shutil.which("bash")
    if found is None:
        return None
    probe = subprocess.run([found, "-c", "exit 0"], capture_output=True, check=False)
    return found if probe.returncode == 0 else None


def run_guard(payload):
    raw = payload if isinstance(payload, str) else json.dumps(payload)
    result = subprocess.run(
        [bash(), str(GUARD)],
        input=raw.encode("utf-8"),
        capture_output=True,
        check=False,
    )
    return result.returncode, result.stderr.decode("utf-8", "replace")


def bash_call(command):
    return {"tool_name": "Bash", "tool_input": {"command": command}}


@unittest.skipIf(bash() is None, "no working bash")
class GuardTests(unittest.TestCase):
    def test_blocks_mutating_commands(self):
        for command in BLOCKED:
            with self.subTest(command=command):
                code, err = run_guard(bash_call(command))
                self.assertEqual(code, 2, command)
                self.assertIn("read-only", err)

    def test_allows_read_only_commands(self):
        for command in ALLOWED:
            with self.subTest(command=command):
                self.assertEqual(run_guard(bash_call(command))[0], 0, command)

    def test_other_tools_and_bad_input_pass_through(self):
        for payload in (
            {"tool_name": "Read", "tool_input": {"file_path": "x"}},
            "not json",
            "",
            {"tool_name": "Bash"},
        ):
            with self.subTest(payload=payload):
                self.assertEqual(run_guard(payload)[0], 0)


class WiringTests(unittest.TestCase):
    def advisors_with_bash(self):
        found = []
        for path in sorted(AGENTS.glob("zeno-*.md")):
            text = path.read_text(encoding="utf-8")
            front = text.split("\n---\n", 1)[0]
            tools = re.search(r"^tools:\s*(.*)$", front, re.MULTILINE)
            advisor = re.search(r"\*\*Decision authority\*\*\s*—\s*Advisor", text)
            if tools and "Bash" in tools.group(1) and advisor:
                found.append(path)
        return found

    def test_every_bash_advisor_carries_the_guard(self):
        advisors = self.advisors_with_bash()
        self.assertEqual(len(advisors), 8, [p.name for p in advisors])
        for path in advisors:
            with self.subTest(agent=path.name):
                front = path.read_text(encoding="utf-8").split("\n---\n", 1)[0]
                self.assertIn("PreToolUse", front)
                self.assertIn("zeno-advisor-guard.sh", front)

    def test_template_requires_the_guard(self):
        text = (AGENTS / "_agent-template.md").read_text(encoding="utf-8")
        self.assertIn("zeno-advisor-guard.sh", text)


if __name__ == "__main__":
    unittest.main()
