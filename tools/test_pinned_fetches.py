"""Skills must not fetch third-party code at a floating version (audit SEC-02, SEC-03)."""

import re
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
    def test_graphify_uv_fetches_use_the_pin(self):
        text = skill_text(GRAPHIFY)
        froms = re.findall(r"--from\s+(\S+)", text)
        self.assertTrue(froms, "expected uv --from calls in the graphify skill")
        for spec in froms:
            with self.subTest(spec=spec):
                self.assertTrue(
                    spec.strip("\"'") == "$GRAPHIFY_PIN" or "==" in spec,
                    f"unpinned uv --from {spec}",
                )

    def test_graphify_pin_is_set_before_first_use(self):
        text = (GRAPHIFY / "SKILL.md").read_text(encoding="utf-8")
        self.assertLess(
            text.index("GRAPHIFY_PIN="), text.index('--from "$GRAPHIFY_PIN"')
        )

    def test_graphify_other_fetch_forms_are_pinned(self):
        text = skill_text(GRAPHIFY)
        specs = re.findall(r"\buvx\s+(?:-\S+\s+)*(\S+)", text)
        specs += re.findall(r"uv tool install\s+(?:-\S+\s+)*(\S+)", text)
        for spec in specs:
            with self.subTest(spec=spec):
                self.assertTrue(
                    "==" in spec or "GRAPHIFY_PIN" in spec, f"unpinned fetch {spec}"
                )

    def test_graphify_pip_installs_are_pinned(self):
        text = skill_text(GRAPHIFY)
        for spec in re.findall(r"pip install\s+(?:-\S+\s+)*(\S+)", text):
            with self.subTest(spec=spec):
                self.assertTrue(
                    "==" in spec or "GRAPHIFY_PIN" in spec, f"unpinned pip {spec}"
                )

    def test_security_scan_pins_agentshield(self):
        text = SCAN.read_text(encoding="utf-8") + skill_text(COMMANDS)
        calls = re.findall(r"npx\s+(?:-\S+\s+)*(ecc-agentshield\S*)", text)
        self.assertTrue(calls)
        for call in calls:
            with self.subTest(call=call):
                self.assertRegex(call, r"^ecc-agentshield@\d+\.\d+\.\d+$")

    def test_security_scan_gates_fix_and_external_modes(self):
        text = SCAN.read_text(encoding="utf-8")
        self.assertNotIn("export ANTHROPIC_API_KEY=", text)
        for flag in ("--fix", "--opus"):
            with self.subTest(flag=flag):
                section = text[text.index(f"scan {flag}") - 600 :]
                self.assertRegex(
                    section[:1200],
                    r"(?i)ask the user|user's approval|explicit approval",
                )


if __name__ == "__main__":
    unittest.main()
