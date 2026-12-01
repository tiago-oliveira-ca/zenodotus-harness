"""Regression tests for the FastAPI guidance (audit 2026-12-01, FA-01..09, PG-03).

Each test pins one corrected rule in the standard or its reviewer agent.
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STANDARD = ROOT / "skills/code-standards/python/frameworks/fastapi.md"
REVIEWER = ROOT / "agents/zeno-fastapi-reviewer.md"


def flat(path):
    return " ".join(path.read_text(encoding="utf-8").split())


def code(path):
    """Concatenated fenced code blocks of a Markdown file."""
    return "\n".join(
        re.findall(r"```\w*\n(.*?)```", path.read_text(encoding="utf-8"), re.DOTALL)
    )


class SecurityTests(unittest.TestCase):
    def test_object_level_authorization_rule(self):
        text = flat(STANDARD)
        self.assertRegex(text, r"(?i)object-level authorization")
        self.assertRegex(text, r"(?i)another (user|caller)'s[^.]*404")
        self.assertIn("owner_id", code(STANDARD))

    def test_server_owned_fields_stay_out_of_write_schemas(self):
        self.assertRegex(flat(STANDARD), r"(?i)server-owned fields")

    def test_reviewer_flags_bola_and_loads_standard(self):
        text = flat(REVIEWER)
        self.assertIn("code-standards/python/frameworks/fastapi.md", text)
        self.assertRegex(text, r"(?i)object-level|BOLA")
        self.assertRegex(text, r"(?i)mass assignment")
        self.assertRegex(text, r"(?i)lifespan")


class CorrectnessTests(unittest.TestCase):
    def test_pydantic_v2_pattern_not_regex(self):
        text = STANDARD.read_text(encoding="utf-8")
        self.assertNotIn("regex=", text)
        self.assertNotRegex(text, r"`regex`")

    def test_def_endpoints_are_for_blocking_io(self):
        text = flat(STANDARD)
        self.assertNotIn("Use regular `def` for pure computation", text)
        self.assertNotIn("get_event_loop", text)
        self.assertIn("asyncio.to_thread", text)

    def test_current_deployment_and_response_apis(self):
        text = flat(STANDARD)
        self.assertNotIn("uvicorn.workers.UvicornWorker", text)
        self.assertIn("uvicorn_worker.UvicornWorker", text)
        self.assertNotRegex(text, r"(?i)use `ORJSONResponse`")

    def test_conflict_maps_to_409(self):
        self.assertNotIn("HTTPException(400)", flat(STANDARD))
        self.assertIn("409", flat(STANDARD))


class LifespanTests(unittest.TestCase):
    def test_lifespan_creates_what_it_closes(self):
        src = code(STANDARD)
        self.assertIn("app.state.http = httpx.AsyncClient(", src)
        start = src.index("async def lifespan")
        body = src[start : src.index("def create_app", start)]
        self.assertLess(
            body.index("finally:"), body.index("await app.state.http.aclose()")
        )


class TestingTests(unittest.TestCase):
    def test_no_sqlite_test_database(self):
        text = STANDARD.read_text(encoding="utf-8")
        self.assertNotIn(":memory:", text)
        self.assertNotIn("`aiosqlite` in-memory", text)

    def test_real_postgres_and_lifespan(self):
        text = flat(STANDARD)
        self.assertRegex(text, r"(?i)testcontainers")
        self.assertIn("LifespanManager", text)
        self.assertNotIn("do NOT use `TestClient`", text)

    def test_examples_use_the_factory(self):
        self.assertNotIn("from app.main import app", code(STANDARD))


class ConsistencyTests(unittest.TestCase):
    def test_ruff_only(self):
        text = STANDARD.read_text(encoding="utf-8")
        self.assertNotRegex(text, r"\|\s*`black`")
        self.assertNotRegex(text, r"\|\s*`isort`")

    def test_repository_is_conditional(self):
        self.assertNotIn(
            "Services call repositories, never SQLAlchemy directly", flat(STANDARD)
        )

    def test_one_transaction_owner(self):
        self.assertRegex(
            flat(STANDARD), r"(?i)one (transaction|commit) (owner|per request)"
        )


if __name__ == "__main__":
    unittest.main()
