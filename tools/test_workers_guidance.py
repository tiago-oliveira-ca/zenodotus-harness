"""Regression tests for the Python Workers audit fixes (FEAT-workers-remediation, 2026-12-02).

Each test pins one corrected worked example so an agent copying it no longer loses or duplicates
messages. Facts come from the reviewers' quoted official docs (rabbitmq.com/docs/dlx,
quorum-queues, confirms, connections; pika FAQ; redis.io streams; postgresql.org locking).
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / "skills"
RABBIT = SKILLS / "code-standards/rabbitmq/SKILL.md"
PIKA = SKILLS / "code-standards/rabbitmq/frameworks/python-pika.md"
PATTERNS = SKILLS / "code-standards/software-architecture/references/design-patterns.md"


def text(path):
    return path.read_text(encoding="utf-8")


def flat(path):
    return " ".join(text(path).split())


class RetryTopologyTests(unittest.TestCase):
    def test_give_up_path_reaches_the_dlq(self):
        for path in (RABBIT, PIKA):
            with self.subTest(path=path.name):
                body = text(path)
                self.assertNotRegex(body, r"requeue=False\)\s*\n\s*#\s*→ goes to DLQ")
                self.assertRegex(body, r"routing_key=['\"]dead['\"]")
                self.assertIn("x-dead-letter-routing-key", body)
                self.assertRegex(
                    flat(path),
                    r"(?i)nack\(requeue=False\)[^.]*always[^.]*x-dead-letter-routing-key",
                )

    def test_attempts_counted_once_per_cycle(self):
        for path in (RABBIT, PIKA):
            with self.subTest(path=path.name):
                self.assertNotIn(
                    "sum(d.get('count', 1) for d in headers['x-death'])", text(path)
                )
                self.assertRegex(
                    text(path), r"reason['\"]?\)?\s*==\s*['\"]rejected['\"]"
                )

    def test_quorum_dead_lettering_is_at_least_once(self):
        for path in (RABBIT, PIKA):
            with self.subTest(path=path.name):
                self.assertRegex(
                    text(path), r"x-dead-letter-strategy'?:\s*'?at-least-once"
                )
                self.assertRegex(text(path), r"x-overflow'?:\s*'?reject-publish")

    def test_delivery_limit_and_no_hot_requeue(self):
        for path in (RABBIT, PIKA):
            with self.subTest(path=path.name):
                self.assertIn("x-delivery-limit", text(path))
                self.assertNotRegex(
                    text(path), r"requeue=[Tt]rue,?\s*#\s*retry via requeue"
                )


class OutboxTests(unittest.TestCase):
    def test_relay_confirms_before_marking_published(self):
        for path in (RABBIT, PIKA):
            with self.subTest(path=path.name):
                body = flat(path)
                self.assertIn("confirm_delivery()", body)
                self.assertNotIn("Outbox Pattern (Guaranteed Delivery)", text(path))
                self.assertRegex(body, r"(?i)outbox[^#]{0,400}at-least-once")
                self.assertRegex(text(path), r"claimed_by")

    def test_one_outbox_schema(self):
        self.assertNotIn("published=False", text(PATTERNS))
        self.assertNotIn("datetime.utcnow()", text(PATTERNS))
        self.assertIn("rabbitmq/SKILL.md", text(PATTERNS))


class DedupTests(unittest.TestCase):
    def test_inbox_in_the_same_transaction(self):
        for path in (RABBIT, PIKA):
            with self.subTest(path=path.name):
                body = text(path)
                self.assertNotIn("sadd('processed_messages'", body)
                self.assertNotIn("expire('processed_messages'", body)
                self.assertRegex(body, r"ON CONFLICT \(message_id\) DO NOTHING")


class ConsumerTests(unittest.TestCase):
    def test_catch_all_nack(self):
        self.assertRegex(
            text(PIKA),
            r"except Exception[^\n]*\n(?:[^\n]*\n){0,2}[^\n]*(basic_nack|on_failure)",
        )

    def test_pika_threading_and_connections(self):
        body = flat(PIKA)
        self.assertIn("add_callback_threadsafe", body)
        self.assertRegex(body, r"(?i)not thread-safe")
        self.assertNotIn(
            "one connection, separate channels for pub and sub", text(PIKA)
        )
        self.assertNotIn(
            "one connection, separate channels for pub and sub", text(RABBIT)
        )

    def test_reconnect_loop_and_failed_publish_handling(self):
        body = text(PIKA)
        self.assertIn("ConnectionClosedByBroker", body)
        self.assertRegex(
            body,
            r"except pika\.exceptions\.NackError[^\n]*:\s*\n(?:[^\n]*\n){0,3}\s*raise",
        )


REDIS = SKILLS / "zeno-stack/zeno-redis-patterns/SKILL.md"
PG_PATTERNS = SKILLS / "zeno-stack/zeno-postgres-patterns/SKILL.md"
PG = SKILLS / "code-standards/database-data-modeling/postgres/SKILL.md"
MIGRATIONS = SKILLS / "zeno-stack/zeno-database-migrations/SKILL.md"


class RedisStreamsTests(unittest.TestCase):
    def test_consumer_recovers_pending_entries(self):
        body = text(REDIS)
        self.assertIn("xautoclaim", body)
        self.assertIn("last_id = '0'", body)
        self.assertIn("{stream: last_id}", body)
        self.assertRegex(body, r":dlq")
        self.assertNotRegex(
            body, r"except Exception:\s*\n\s*pass\s*# group already exists"
        )
        self.assertIn("BUSYGROUP", body)

    def test_streams_durability_and_ttl_rule(self):
        body = flat(REDIS)
        self.assertRegex(body, r"(?i)appendfsync")
        self.assertRegex(body, r"(?i)except stream")


class PostgresQueueTests(unittest.TestCase):
    def test_lease_and_fencing(self):
        for path in (PG_PATTERNS, PG):
            with self.subTest(path=path.name):
                body = text(path)
                self.assertIn("locked_until", body)
                self.assertRegex(body, r"locked_by = :me|locked_by = \$\d")
        self.assertRegex(flat(PG), r"(?i)claim[^.]*commit[^.]*then process")
        self.assertIn("attempts < $max", text(PG_PATTERNS))
        self.assertRegex(
            text(PG_PATTERNS), r"status = 'dead'[^\n]*\n?[^\n]*attempts >= \$max"
        )

    def test_pooling_caveat_and_notify(self):
        body = flat(PG_PATTERNS)
        self.assertNotIn(
            "No session-level features (advisory locks, `SET LOCAL`, prepared statements)",
            text(PG_PATTERNS),
        )
        self.assertRegex(
            body, r"(?i)pg_advisory_xact_lock[^|]*fine|transaction-scoped[^|]*fine"
        )
        self.assertRegex(
            flat(PG) + flat(PG_PATTERNS), r"(?i)NOTIFY[^.]*(hint|not durable)"
        )

    def test_advisory_lock_and_bloat(self):
        self.assertNotIn("hashtext(", text(PG))
        self.assertIn("n_dead_tup", text(PG))


class MigrationBackfillTests(unittest.TestCase):
    def test_backfill_terminates(self):
        body = text(MIGRATIONS)
        self.assertIn("email IS NOT NULL", body)
        self.assertNotRegex(
            body,
            r"normalized_email IS NULL\s*\n\s*LIMIT batch_size\s*\n\s*FOR UPDATE SKIP LOCKED",
        )
        self.assertRegex(flat(MIGRATIONS), r"(?i)outside (a|any) transaction")


WORKERS = SKILLS / "code-standards/python/references/workers.md"
API = SKILLS / "zeno-stack/zeno-api-design/SKILL.md"


class WorkersReferenceTests(unittest.TestCase):
    def test_sections(self):
        body = text(WORKERS)
        for heading in (
            "## 1. Choose the simplest execution model",
            "## 2. Lifecycle",
            "## 3. Structured concurrency",
            "## 4. Idempotency handshake",
            "## 5. Retries and failures",
            "## 6. API → worker",
            "## 7. Tests that gate worker code",
        ):
            self.assertIn(heading, body)
        for phrase in (
            "SIGTERM",
            "TaskGroup",
            "Semaphore",
            "asyncio.timeout",
            "CancelledError",
            "Idempotency-Key",
            "No new task framework by default",
            "aio-pika",
        ):
            self.assertIn(phrase, body)

    def test_routed_from_code_standards_and_python(self):
        self.assertIn(
            "python/references/workers.md", text(SKILLS / "code-standards/SKILL.md")
        )
        self.assertIn(
            "references/workers.md", text(SKILLS / "code-standards/python/SKILL.md")
        )

    def test_api_design_teaches_idempotency_keys(self):
        body = flat(API)
        self.assertIn("Idempotency-Key", body)
        self.assertRegex(body, r"(?i)webhook[^.]*event[_ ]id")


class ShippedExampleFollowupTests(unittest.TestCase):
    """Defects introduced by edits made after review approval (2026-12-02)."""

    def test_redis_startup_drain_ends_when_an_entry_keeps_failing(self):
        blocks = re.findall(r"```python\n(.*?)```", text(REDIS), re.S)
        source = next(b for b in blocks if "def consume(stream" in b)
        source = source[source.index("def handle(") :]

        class FakeRedis:
            reads = 0

            def xreadgroup(self, group, consumer, streams, **kwargs):
                FakeRedis.reads += 1
                if FakeRedis.reads > 20:
                    raise AssertionError("startup drain never ends")
                after = next(iter(streams.values()))
                entries = [e for e in (("1-0", {}), ("2-0", {})) if e[0] > after]
                return [("s", entries)]

        class Stopped:
            def is_set(self):
                return True

        class Log:
            def exception(self, *args, **kwargs):
                pass

        def process(data):
            raise RuntimeError("always fails")

        scope = {
            "r": FakeRedis(),
            "process": process,
            "logger": Log(),
            "MAX_DELIVERIES": 5,
        }
        exec(source, scope)
        scope["consume"]("s", "g", "c", Stopped())
        self.assertEqual(FakeRedis.reads, 2)

    def test_run_consumer_signature_is_definable(self):
        self.assertNotIn("on_message=on_message", text(PIKA))
        self.assertIn("run_consumer(stop, handler)", text(WORKERS))

    def test_length_limit_advice_matches_the_examples(self):
        for path in (RABBIT, PIKA):
            with self.subTest(path=path.name):
                self.assertNotRegex(
                    text(path), r"(?i)no `?x-message-ttl`?( or |\s*/\s*)`?x-max-length"
                )


if __name__ == "__main__":
    unittest.main()
