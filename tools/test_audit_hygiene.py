"""Regression tests for audit findings SEC-04, SEC-06, SEC-07 and PY-06 (2026-12-01)."""

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GRAPHIFY = ROOT / "skills/graphify/SKILL.md"
IMPACT = ROOT / "skills/zeno/references/impact-analysis.md"
GIT_WORKFLOW = ROOT / "skills/zeno-stack/zeno-git-workflow/SKILL.md"
SAVE_RESULTS = ROOT / "skills/zeno-stack/zeno-skill-stocktake/scripts/save-results.sh"
CI = ROOT / ".github/workflows/ci.yml"


def flat(path):
    return " ".join(path.read_text(encoding="utf-8").split())


def working(tool):
    found = shutil.which(tool)
    if found is None:
        return None
    ok = subprocess.run([found, "--version"], capture_output=True, check=False)
    return found if ok.returncode == 0 else None


def precommit_snippet():
    text = GIT_WORKFLOW.read_text(encoding="utf-8")
    start = text.index("# .git/hooks/pre-commit")
    block = text[text.rindex("```bash", 0, start) + len("```bash") :]
    return block[: block.index("```")]


class GraphProvenanceTests(unittest.TestCase):
    def test_fast_path_treats_foreign_graph_as_advisory(self):
        text = flat(GRAPHIFY)
        self.assertRegex(text, r"(?i)advisory")
        self.assertIn("git ls-files graphify-out", text)

    def test_impact_analysis_cross_checks_with_grep(self):
        self.assertRegex(flat(IMPACT), r"(?i)not built in this session[^.]*grep")


@unittest.skipIf(
    working("bash") is None or working("git") is None, "needs bash and git"
)
class PrecommitSnippetTests(unittest.TestCase):
    def test_snippet_is_fetch_free_and_nul_safe(self):
        snippet = precommit_snippet()
        self.assertNotRegex(snippet, r"npx (?!--no-install)")
        self.assertIn("xargs -0", snippet)
        self.assertNotIn("xargs -r", snippet)

    @unittest.skipIf(working("ruff") is None, "needs ruff")
    def test_filename_with_space_reaches_ruff(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            run = lambda *a: subprocess.run(  # noqa: E731
                a, cwd=repo, capture_output=True, text=True, check=False
            )
            run("git", "init", "-q")
            (repo / "a b.py").write_text("x=1\n", encoding="utf-8")  # unformatted
            run("git", "add", "a b.py")
            hook = repo / "hook.sh"
            hook.write_text(precommit_snippet(), encoding="utf-8")
            result = run(working("bash"), str(hook))
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("a b.py", result.stdout + result.stderr)
        self.assertNotIn("No such file", result.stdout + result.stderr)

    @unittest.skipIf(working("ruff") is None, "needs ruff")
    def test_subdirectory_file_and_nothing_staged(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            (repo / "src" / "pkg").mkdir(parents=True)
            run = lambda *a: subprocess.run(  # noqa: E731
                a, cwd=repo, capture_output=True, text=True, check=False
            )
            run("git", "init", "-q")
            hook = Path(tmp) / "hook.sh"
            hook.write_text(precommit_snippet(), encoding="utf-8")
            empty = run(working("bash"), str(hook))
            self.assertEqual(empty.returncode, 0, empty.stdout + empty.stderr)
            (repo / "src" / "pkg" / "c d.py").write_text("y=2\n", encoding="utf-8")
            run("git", "add", "src/pkg/c d.py")
            staged = run(working("bash"), str(hook))
        self.assertNotEqual(staged.returncode, 0)
        self.assertIn("c d.py", staged.stdout + staged.stderr)


@unittest.skipIf(working("bash") is None or working("jq") is None, "needs bash and jq")
class SaveResultsTests(unittest.TestCase):
    def save(self, results, batch):
        return subprocess.run(
            [working("bash"), str(SAVE_RESULTS), str(results)],
            input=json.dumps(batch),
            capture_output=True,
            text=True,
            check=False,
        )

    def test_invalid_json_leaves_results_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            results = Path(tmp) / "results.json"
            results.write_text('{"skills": {"a": 1}}', encoding="utf-8")
            bad = subprocess.run(
                [working("bash"), str(SAVE_RESULTS), str(results)],
                input="not json",
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(bad.returncode, 1)
            self.assertEqual(
                results.read_text(encoding="utf-8"), '{"skills": {"a": 1}}'
            )
            self.assertEqual(
                sorted(p.name for p in Path(tmp).iterdir()), ["results.json"]
            )

    def test_mode_and_progress_update_only_when_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            results = Path(tmp) / "results.json"
            self.save(
                results, {"skills": {}, "mode": "full", "batch_progress": {"n": 1}}
            )
            self.save(results, {"skills": {"b": {}}})
            data = json.loads(results.read_text(encoding="utf-8"))
            self.assertEqual(data["mode"], "full")
            self.assertEqual(data["batch_progress"], {"n": 1})
            self.save(results, {"skills": {}, "mode": "quick"})
            self.assertEqual(
                json.loads(results.read_text(encoding="utf-8"))["mode"], "quick"
            )

    def test_first_write_is_atomic(self):
        text = SAVE_RESULTS.read_text(encoding="utf-8")
        self.assertNotRegex(text, r'<<<\s*"\$batch"\s*>\s*"\$results_json"')

    def test_large_batch_and_merge(self):
        with tempfile.TemporaryDirectory() as tmp:
            results = Path(tmp) / "results.json"
            first = self.save(results, {"skills": {"a": {"sha256": "1"}}})
            self.assertEqual(first.returncode, 0, first.stderr)
            big = {"skills": {f"s{i}": {"note": "x" * 300} for i in range(1000)}}
            second = self.save(results, big)
            self.assertEqual(second.returncode, 0, second.stderr)
            data = json.loads(results.read_text(encoding="utf-8"))
        self.assertEqual(len(data["skills"]), 1001)
        self.assertIn("evaluated_at", data)
        self.assertNotIn("--argjson batch", SAVE_RESULTS.read_text(encoding="utf-8"))


class RuffGateTests(unittest.TestCase):
    def test_config_and_pinned_ci_step(self):
        self.assertTrue((ROOT / "ruff.toml").is_file())
        ci = CI.read_text(encoding="utf-8")
        self.assertRegex(ci, r"pip install[^\n]*ruff==\d+\.\d+\.\d+")
        self.assertIn("ruff check", ci)
        self.assertIn("ruff format --check", ci)


if __name__ == "__main__":
    unittest.main()
