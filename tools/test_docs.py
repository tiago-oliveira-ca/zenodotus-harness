"""The documentation set is complete, linked and in step with the source (FEAT-full-documentation)."""

import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
LINK = re.compile(r"\]\(([^)#\s]+)(?:#[^)]*)?\)")


class DocsTests(unittest.TestCase):
    def test_reference_matches_the_source(self):
        result = subprocess.run(
            [sys.executable, str(ROOT / "tools/docs/build_reference.py"), "--check"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_links_resolve(self):
        pages = sorted(DOCS.rglob("*.md")) + [ROOT / "README.md"]
        for page in pages:
            for target in LINK.findall(page.read_text(encoding="utf-8")):
                if re.match(r"^[a-z]+:", target):
                    continue
                with self.subTest(
                    page=page.relative_to(ROOT).as_posix(), target=target
                ):
                    self.assertTrue((page.parent / target).resolve().exists())

    def test_index_links_every_page(self):
        index = (DOCS / "README.md").read_text(encoding="utf-8")
        for folder in ("user-guide", "technical", "reference"):
            pages = sorted((DOCS / folder).glob("*.md"))
            self.assertGreaterEqual(len(pages), 4, folder)
            for page in pages:
                with self.subTest(page=page.name):
                    self.assertIn(f"]({folder}/{page.name})", index)
        self.assertIn(
            "](docs/README.md)", (ROOT / "README.md").read_text(encoding="utf-8")
        )


if __name__ == "__main__":
    unittest.main()
