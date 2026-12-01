"""stocktake's Codex target scans Codex's skills folders (~/.agents/skills, .agents/skills)."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPTS = (
    Path(__file__).resolve().parent.parent
    / "skills/zeno-stack/zeno-skill-stocktake/scripts"
)


def tool(name):
    found = shutil.which(name)
    if found is None:
        return None
    ok = subprocess.run([found, "--version"], capture_output=True, check=False)
    return found if ok.returncode == 0 else None


@unittest.skipIf(tool("bash") is None or tool("jq") is None, "needs bash and jq")
class CodexPathTests(unittest.TestCase):
    def test_scan_finds_global_and_project_agents_skills(self):
        with tempfile.TemporaryDirectory() as tmp:
            home, project = Path(tmp) / "home", Path(tmp) / "project"
            for root in (home / ".agents/skills", project / ".agents/skills"):
                skill = root / "probe-skill"
                skill.mkdir(parents=True)
                (skill / "SKILL.md").write_text(
                    "---\nname: probe-skill\ndescription: x\n---\nbody\n",
                    encoding="utf-8",
                )
            env = {k: v for k, v in os.environ.items() if k != "ZENO_AGENTS_SKILLS_DIR"}
            env["HOME"] = str(home)
            result = subprocess.run(
                [tool("bash"), str(SCRIPTS / "scan.sh"), "--target", "codex"],
                cwd=project,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        summary = json.loads(result.stdout)["scan_summary"]
        self.assertTrue(summary["global"]["found"], summary)
        self.assertTrue(summary["project"]["found"], summary)


if __name__ == "__main__":
    unittest.main()
