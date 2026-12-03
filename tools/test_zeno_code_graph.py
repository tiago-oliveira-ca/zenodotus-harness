"""Behavioral tests for Zeno-owned code impact graphs."""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = (
    Path(__file__).resolve().parent.parent / "skills/graphify/scripts/code_graph.py"
)


def run(*args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *map(str, args)],
        capture_output=True,
        text=True,
        timeout=10,
    )


@unittest.skipUnless(
    os.open in os.supports_dir_fd
    and os.stat in os.supports_dir_fd
    and os.scandir in os.supports_fd
    and hasattr(os, "O_NOFOLLOW")
    and hasattr(os, "O_DIRECTORY"),
    "descriptor-anchored traversal is unavailable",
)
class CodeGraphTests(unittest.TestCase):
    def test_build_and_reverse_impact_without_overwriting(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "repo"
            root.mkdir()
            (root / "library.py").write_text("def f(): pass\n", encoding="utf-8")
            (root / "app.py").write_text("import library\n", encoding="utf-8")
            output = Path(tmp).resolve() / "owned.json"
            built = run("build", "--root", root, "--out", output)
            self.assertEqual(built.returncode, 0, built.stderr)
            graph = json.loads(output.read_text())
            self.assertIn(
                {"source": "app.py", "target": "library.py", "relation": "imports"},
                graph["links"],
            )
            result = run("impact", "--graph", output, "--node", "library.py")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("app.py", json.loads(result.stdout)["impacted"])
            before = output.read_bytes()
            self.assertNotEqual(
                run("build", "--root", root, "--out", output).returncode, 0
            )
            self.assertEqual(output.read_bytes(), before)

    def test_existing_undirected_graph_is_read_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            graph = Path(tmp).resolve() / "graph.json"
            graph.write_text(
                json.dumps(
                    {
                        "directed": False,
                        "nodes": [
                            {"id": "a", "label": "alpha"},
                            {"id": "b", "label": "beta"},
                        ],
                        "links": [{"source": "a", "target": "b"}],
                    }
                )
            )
            before = graph.read_bytes()
            result = run("impact", "--graph", graph, "--node", "alpha")
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)
            self.assertIn("beta", report["impacted"])
            self.assertTrue(report["advisory"])
            self.assertEqual(graph.read_bytes(), before)

    def test_module_collision_refuses_to_create_graph(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "repo"
            root.mkdir()
            (root / "pkg.py").write_text("")
            (root / "pkg").mkdir()
            (root / "pkg/__init__.py").write_text("")
            out = Path(tmp).resolve() / "out.json"
            self.assertNotEqual(
                run("build", "--root", root, "--out", out).returncode, 0
            )
            self.assertFalse(out.exists())

    @unittest.skipUnless(hasattr(os, "mkfifo"), "requires FIFO")
    def test_fifo_graph_is_rejected_without_blocking(self):
        with tempfile.TemporaryDirectory() as tmp:
            fifo = Path(tmp).resolve() / "graph.json"
            os.mkfifo(fifo)
            self.assertNotEqual(
                run("impact", "--graph", fifo, "--node", "a").returncode, 0
            )

    def test_source_total_budget_is_enforced(self):
        spec = importlib.util.spec_from_file_location("owned_graph", SCRIPT)
        graph = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(graph)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "one.py").write_text("x=1\n")
            (root / "two.py").write_text("y=2\n")
            graph.MAX_TOTAL_SOURCE = 4
            with self.assertRaises(ValueError):
                graph.collect_sources(str(root))

    def test_graph_structural_budget_rejects_dense_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            graph = Path(tmp).resolve() / "graph.json"
            graph.write_text('{"nodes":[' + ",".join(["0"] * 500001) + '],"links":[]}')
            result = run("impact", "--graph", graph, "--node", "a")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("budget", result.stderr)
            spec = importlib.util.spec_from_file_location(
                "owned_graph_preflight", SCRIPT
            )
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            with mock.patch.object(
                module.json,
                "loads",
                side_effect=AssertionError("decoded before budget"),
            ):
                with self.assertRaisesRegex(ValueError, "budget"):
                    module.impact(str(graph), "a", 2)

    def test_src_layout_reports_unresolved_and_accepts_explicit_source_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "repo"
            source = root / "src"
            source.mkdir(parents=True)
            (source / "app.py").write_text("import library\n")
            (source / "library.py").write_text("pass\n")
            outer = Path(tmp).resolve() / "outer.json"
            built = run("build", "--root", root, "--out", outer)
            self.assertEqual(built.returncode, 0, built.stderr)
            self.assertGreater(json.loads(outer.read_text())["unresolved_imports"], 0)
            focused = Path(tmp).resolve() / "focused.json"
            built = run("build", "--root", source, "--out", focused)
            self.assertEqual(built.returncode, 0, built.stderr)
            result = run("impact", "--graph", focused, "--node", "library.py")
            self.assertIn("app.py", json.loads(result.stdout)["impacted"])

    def test_package_relative_import_from_parent_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "repo"
            package = root / "pkg"
            package.mkdir(parents=True)
            (package / "__init__.py").write_text("from . import child\n")
            (package / "child.py").write_text("pass\n")
            graph = Path(tmp).resolve() / "out.json"
            result = run("build", "--root", root, "--out", graph)
            self.assertEqual(result.returncode, 0, result.stderr)
            impact = run("impact", "--graph", graph, "--node", "pkg/child.py")
            self.assertIn("pkg/__init__.py", json.loads(impact.stdout)["impacted"])

    def test_punctuation_in_node_label_does_not_count_as_structure(self):
        with tempfile.TemporaryDirectory() as tmp:
            graph = Path(tmp).resolve() / "graph.json"
            label = "," * 500001
            graph.write_text(
                json.dumps({"nodes": [{"id": "a", "label": label}], "links": []})
            )
            result = run("impact", "--graph", graph, "--node", "a")
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_legacy_impact_includes_source_locations(self):
        with tempfile.TemporaryDirectory() as tmp:
            graph = Path(tmp).resolve() / "graph.json"
            graph.write_text(
                json.dumps(
                    {
                        "directed": True,
                        "nodes": [
                            {
                                "id": "a",
                                "label": "caller",
                                "source_file": "app.py",
                                "source_location": "L4",
                            },
                            {
                                "id": "b",
                                "label": "callee",
                                "source_file": "lib.py",
                                "source_location": "L2",
                            },
                        ],
                        "links": [{"source": "a", "target": "b"}],
                    }
                )
            )
            result = run("impact", "--graph", graph, "--node", "b")
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(report["details"][0]["source_file"], "app.py")
            self.assertEqual(report["details"][0]["source_location"], "L4")

    def test_utf16_graph_is_rejected_before_json_decoding(self):
        spec = importlib.util.spec_from_file_location("owned_graph_encoding", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp).resolve() / "graph.json"
            path.write_bytes('{"nodes":[],"links":[]}'.encode("utf-16"))
            with mock.patch.object(
                module.json, "loads", side_effect=AssertionError("decoded JSON")
            ):
                with self.assertRaises((ValueError, UnicodeError)):
                    module.impact(str(path), "x", 2)

    def test_mixed_imports_expose_unresolved_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "repo"
            root.mkdir()
            (root / "local.py").write_text("pass\n")
            (root / "app.py").write_text("import local, missing\n")
            out = Path(tmp).resolve() / "graph.json"
            result = run("build", "--root", root, "--out", out)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["unresolved_imports"], 1)
            impact = run("impact", "--graph", out, "--node", "local.py")
            self.assertEqual(json.loads(impact.stdout)["unresolved_imports"], 1)

    def test_dotted_import_impacts_all_package_initializers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "repo"
            child = root / "pkg" / "nested"
            child.mkdir(parents=True)
            (root / "app.py").write_text("import pkg.nested.mod\n")
            (root / "pkg/__init__.py").write_text("pass\n")
            (child / "__init__.py").write_text("pass\n")
            (child / "mod.py").write_text("pass\n")
            out = Path(tmp).resolve() / "graph.json"
            result = run("build", "--root", root, "--out", out)
            self.assertEqual(result.returncode, 0, result.stderr)
            for node in (
                "pkg/__init__.py",
                "pkg/nested/__init__.py",
                "pkg/nested/mod.py",
            ):
                impact = run("impact", "--graph", out, "--node", node)
                self.assertIn("app.py", json.loads(impact.stdout)["impacted"])

    def test_excessive_dotted_import_is_bounded(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "repo"
            root.mkdir()
            (root / "app.py").write_text("import " + ".".join(["a"] * 500) + "\n")
            out = Path(tmp).resolve() / "graph.json"
            result = run("build", "--root", root, "--out", out)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(out.exists())

    def test_source_symlink_is_refused_without_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "repo"
            root.mkdir()
            outside = Path(tmp).resolve() / "external.py"
            outside.write_text("pass\n")
            (root / "link.py").symlink_to(outside)
            out = Path(tmp).resolve() / "graph.json"
            result = run("build", "--root", root, "--out", out)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(out.exists())

    def test_edge_expansion_budget_fails_before_output_creation(self):
        spec = importlib.util.spec_from_file_location("owned_graph_edge_budget", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "repo"
            package = root / "pkg"
            package.mkdir(parents=True)
            (root / "app.py").write_text("import pkg.child\n")
            (package / "__init__.py").write_text("pass\n")
            (package / "child.py").write_text("pass\n")
            output = Path(tmp).resolve() / "out.json"
            module.MAX_EDGES = 1
            with self.assertRaisesRegex(ValueError, "budget"):
                module.build(str(root), str(output))
            self.assertFalse(output.exists())

    def test_path_and_graph_size_budgets_reject_before_output(self):
        spec = importlib.util.spec_from_file_location("owned_graph_size_budget", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "repo"
            root.mkdir()
            (root / "example.py").write_text("pass\n")
            output = Path(tmp).resolve() / "out.json"
            with mock.patch.object(module, "MAX_PATH_BYTES", 1):
                with self.assertRaisesRegex(ValueError, "path budget"):
                    module.build(str(root), str(output))
            self.assertFalse(output.exists())
            with mock.patch.object(module, "MAX_GRAPH", 20):
                with self.assertRaisesRegex(ValueError, "node budget"):
                    module.build(str(root), str(output))
            self.assertFalse(output.exists())

    def test_invalid_graph_and_missing_node_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp).resolve() / "graph.json"
            path.write_text(
                '{"nodes":[],"links":[{"source":"missing","target":"missing"}]}'
            )
            self.assertNotEqual(
                run("impact", "--graph", path, "--node", "missing").returncode, 0
            )

    def test_syntax_errors_and_symlinks_are_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "repo"
            root.mkdir()
            (root / "bad.py").write_text("def (\n")
            output = Path(tmp).resolve() / "owned.json"
            result = run("build", "--root", root, "--out", output)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(output.exists())


class UnsupportedPlatformTests(unittest.TestCase):
    def test_source_traversal_fails_closed_when_unavailable(self):
        spec = importlib.util.spec_from_file_location(
            "owned_graph_no_traversal", SCRIPT
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with mock.patch.object(module, "SAFE_TRAVERSAL", False):
            with self.assertRaisesRegex(ValueError, "unavailable"):
                module.open_root(".")


if __name__ == "__main__":
    unittest.main()
