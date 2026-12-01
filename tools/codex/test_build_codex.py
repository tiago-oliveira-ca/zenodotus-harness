"""Regression tests for the Codex skills-tree generator."""

import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

MODULE_PATH = Path(__file__).with_name("build_codex.py")
SPEC = importlib.util.spec_from_file_location("build_codex", MODULE_PATH)
build_codex = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(build_codex)


class PathRewriteTests(unittest.TestCase):
    """Generated Codex skills must point at Codex's skills folder, ~/.agents/skills."""

    def test_skills_path_maps_to_agents(self):
        text = "Skills live in ~/.claude/skills/zeno and settings in ~/.claude/settings.json."
        self.assertEqual(
            build_codex.apply_class_a(text),
            "Skills live in ~/.agents/skills/zeno and settings in ~/.codex/settings.json.",
        )

    def test_project_skills_path_maps_to_agents(self):
        self.assertEqual(
            build_codex.apply_class_a(
                "Project skills: .claude/skills/x; config .claude/settings.json"
            ),
            "Project skills: .agents/skills/x; config .codex/settings.json",
        )


class OutputPathValidationTests(unittest.TestCase):
    """Ensure generation cannot recursively delete protected paths."""

    def test_rejects_repository_root_and_paths_inside_it(self):
        candidates = [
            build_codex.ROOT,
            build_codex.ROOT / "skills",
            build_codex.ROOT / "scratch",
        ]

        for candidate in candidates:
            with self.subTest(candidate=candidate), self.assertRaises(ValueError):
                build_codex.validate_output_path(candidate)

    def test_rejects_repository_ancestors(self):
        for candidate in build_codex.ROOT.parents:
            with self.subTest(candidate=candidate), self.assertRaises(ValueError):
                build_codex.validate_output_path(candidate)

    def test_rejects_codex_home_and_paths_inside_it(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            codex_home = Path(temporary_dir) / "codex-home"
            with mock.patch.dict(os.environ, {"CODEX_HOME": str(codex_home)}):
                for candidate in [codex_home, codex_home / "skills"]:
                    with (
                        self.subTest(candidate=candidate),
                        self.assertRaises(ValueError),
                    ):
                        build_codex.validate_output_path(candidate)

    def test_accepts_external_scratch_directory(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            candidate = Path(temporary_dir) / "generated"

            self.assertEqual(
                build_codex.validate_output_path(candidate),
                candidate.resolve(),
            )

    def test_refuses_to_overwrite_unowned_existing_directory(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            candidate = Path(temporary_dir) / "documents"
            candidate.mkdir()
            sentinel = candidate / "keep.txt"
            sentinel.write_text("user data")

            with self.assertRaises(ValueError):
                build_codex.prepare_output_directory(candidate)

            self.assertEqual(sentinel.read_text(), "user data")

    def test_overwrites_directory_with_generator_marker(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            candidate = Path(temporary_dir) / "generated"
            candidate.mkdir()
            marker = candidate / build_codex.GENERATED_MARKER
            marker.write_text(f"{build_codex.ROOT}\n")
            stale_file = candidate / "stale.txt"
            stale_file.write_text("old output")

            build_codex.prepare_output_directory(candidate)

            self.assertFalse(stale_file.exists())
            self.assertEqual(marker.read_text(), f"{build_codex.ROOT}\n")


class ReportValidationTests(unittest.TestCase):
    """Ensure incomplete folding is a build failure."""

    def test_missing_fold_targets_are_fatal(self):
        report = {
            "folded": [],
            "relocated": [],
            "missing_targets": ["skills/missing/SKILL.md"],
            "errors": [],
        }

        self.assertTrue(build_codex.report_has_failures(report))

    def test_complete_report_is_successful(self):
        report = {
            "folded": ["agents/example.md"],
            "relocated": [],
            "missing_targets": [],
            "errors": [],
        }

        self.assertFalse(build_codex.report_has_failures(report))

    def test_main_exits_nonzero_when_a_fold_target_is_missing(self):
        def record_missing_target(_fold_map, _out_root, report):
            report["missing_targets"].append("skills/missing/SKILL.md")

        with (
            tempfile.TemporaryDirectory() as temporary_dir,
            mock.patch.object(
                sys,
                "argv",
                ["build_codex.py", "--out", str(Path(temporary_dir) / "output")],
            ),
            mock.patch.object(build_codex, "copy_skills_tree"),
            mock.patch.object(build_codex, "fold_agents", record_missing_target),
            mock.patch.object(build_codex, "fold_commands"),
            mock.patch.object(
                build_codex, "load_fold_map", return_value={"excluded": []}
            ),
            self.assertRaises(SystemExit) as raised,
        ):
            build_codex.main()

        self.assertEqual(raised.exception.code, 1)


class GeneratedGateOneTests(unittest.TestCase):
    """Generated Codex Gate 1 guidance must be usable without the Claude registry."""

    def test_generated_zeno_insight_routes_codex_through_skills(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            output = Path(temporary_dir) / "generated"
            result = subprocess.run(
                [sys.executable, str(MODULE_PATH), "--out", str(output)],
                capture_output=True,
                check=False,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            text = (output / "skills" / "zeno-insight" / "SKILL.md").read_text(
                encoding="utf-8"
            )
        insight = " ".join(text.split())

        self.assertIn("matching domain-owning skill", insight)
        self.assertIn("provisional card", insight)
        self.assertIn("No user question remained", insight)
        self.assertNotIn("look them up in `agents/REGISTRY.md`", insight)


def bash_blocks(markdown):
    """Return the bodies of ```bash fenced blocks in a markdown document."""
    blocks, current = [], None
    for line in markdown.splitlines():
        if current is None and line.strip() == "```bash":
            current = []
        elif current is not None and line.strip() == "```":
            blocks.append("\n".join(current))
            current = None
        elif current is not None:
            current.append(line)
    return blocks


def working_bash():
    """Return a bash that actually runs, or None.

    On a Windows runner, `bash` on Python's PATH can be System32's WSL launcher, which exits 1
    with no output when no Linux distro is installed, so being on PATH proves nothing.
    """
    bash = shutil.which("bash")
    if bash is None:
        return None
    probe = subprocess.run(
        [bash, "-c", "exit 0"], capture_output=True, text=True, check=False
    )
    return bash if probe.returncode == 0 else None


class GeneratedCostReportTests(unittest.TestCase):
    """The Codex cost report must read the file the Codex Stop hook writes, and run."""

    def test_generated_cost_report_reads_codex_metrics_and_parses(self):
        with tempfile.TemporaryDirectory() as temporary_dir:
            output = Path(temporary_dir) / "generated"
            result = subprocess.run(
                [sys.executable, str(MODULE_PATH), "--out", str(output)],
                capture_output=True,
                check=False,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            text = (
                output / "skills" / "zeno-stack" / "zeno-cost-report" / "SKILL.md"
            ).read_text(encoding="utf-8")

        blocks = [b for b in bash_blocks(text) if "costs.jsonl" in b]
        self.assertEqual(len(blocks), 2)
        for block in blocks:
            self.assertIn('".codex/metrics/costs.jsonl"', block)
            self.assertNotIn(".claude", block)
        bash = working_bash()
        if bash is None:
            self.skipTest(
                "no working bash (e.g. the WSL launcher with no distro on Windows)"
            )
        for block in blocks:
            # Bytes, not text: text mode would turn "\n" into "\r\n" on Windows.
            parsed = subprocess.run(
                [bash, "-n"],
                input=block.encode("utf-8"),
                capture_output=True,
                check=False,
            )
            self.assertEqual(
                parsed.returncode, 0, parsed.stderr.decode("utf-8", "replace")
            )
            self.assert_node_parses(block)

    def assert_node_parses(self, block):
        """`bash -n` only proves the quotes balance; parse the JS itself too."""
        node = shutil.which("node")
        if node is None:
            self.skipTest("node not installed")
        start = block.index("node -e '") + len("node -e '")
        script = block[start : block.rindex("'")]
        with tempfile.TemporaryDirectory() as temporary_dir:
            path = Path(temporary_dir) / "report.js"
            path.write_text(script, encoding="utf-8")
            checked = subprocess.run(
                [node, "--check", str(path)],
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(checked.returncode, 0, checked.stderr)


if __name__ == "__main__":
    unittest.main()
