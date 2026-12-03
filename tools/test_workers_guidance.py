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

    def test_outcome_updates_fence_each_claim_generation(self):
        for path in (RABBIT, PIKA):
            with self.subTest(path=path.name):
                body = text(path)
                relay = (
                    body[body.index("def relay_once(") :]
                    if path == PIKA
                    else body[body.index("function relay_once(") :]
                )
                self.assertIn("RETURNING id, event_type, payload, attempts", relay)
                for outcome in ("SET last_error", "SET status = 'PUBLISHED'"):
                    statement = relay[relay.index(outcome) :].split("db.execute(", 1)[0]
                    self.assertIn("claimed_by = :me", statement)
                    self.assertIn("attempts = :claim_attempt", statement)
                    self.assertIn("status = 'PENDING'", statement)
                    self.assertIn("claim_attempt=row.attempts", statement)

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


FASTAPI = SKILLS / "code-standards/python/frameworks/fastapi.md"
AIRFLOW = SKILLS / "code-standards/python/frameworks/airflow.md"
IDIOMS = SKILLS / "code-standards/python/references/pythonic-idioms.md"
OPERATIONS = SKILLS / "code-standards/rabbitmq/references/operations.md"


class FastapiWorkerTests(unittest.TestCase):
    def test_fan_out_is_bounded_and_sessions_are_not_shared(self):
        body = flat(FASTAPI)
        self.assertNotIn("Use `asyncio.gather()`", body)
        self.assertNotIn("**`asyncio.gather()`:**", body)
        self.assertRegex(body, r"TaskGroup[^#]{0,200}Semaphore")
        self.assertRegex(body, r"(?i)one `AsyncSession` per concurrent task")
        self.assertNotIn("Parallel async calls", body)
        self.assertNotIn("or `run_in_executor`", body)

    def test_durable_job_path(self):
        body = flat(FASTAPI)
        for needle in ("202 Accepted", "outbox", "references/workers.md"):
            self.assertIn(needle, body)
        self.assertRegex(body, r"(?i)pass ids")


class AirflowTests(unittest.TestCase):
    def test_timeouts_overlap_and_intervals(self):
        body = flat(AIRFLOW)
        self.assertIn('"execution_timeout": timedelta(', body)
        self.assertRegex(body, r"max_active_runs=1")
        self.assertRegex(body, r"use pools to cap")
        self.assertRegex(body, r"(?i)asset-triggered[^#]{0,200}data_interval")

    def test_start_dates_are_timezone_aware(self):
        self.assertNotIn("start_date=datetime(", text(AIRFLOW))
        self.assertIn('pendulum.datetime(2024, 1, 1, tz="UTC")', text(AIRFLOW))

    def test_idempotent_write_example(self):
        body = text(AIRFLOW)
        self.assertRegex(
            body,
            r"\.run\(\s*\[\s*\"DELETE FROM[^\]]*INSERT INTO[^\]]*\],\s*parameters=interval,\s*autocommit=False",
        )
        self.assertRegex(
            body, r"data_interval_start\"\) is None[^`]*AirflowFailException"
        )

    def test_every_pendulum_snippet_imports_it(self):
        for fence in re.findall(r"```python\n(.*?)```", text(AIRFLOW), re.DOTALL):
            for part in re.split(r"(?m)^# [✅❌]", fence):
                if "pendulum." in part:
                    self.assertIn("import pendulum", part)

    def test_sensors_do_not_hold_slots(self):
        self.assertRegex(
            flat(AIRFLOW), r"sensors their own `timeout` with `mode=.reschedule.`"
        )


class LeftoverTests(unittest.TestCase):
    def test_facade_charge_has_an_idempotency_key(self):
        body = text(PATTERNS)
        self.assertRegex(body, r"_payment\.charge\([^)]*idempotency_key=")
        self.assertEqual(
            len(re.findall(r"def charge\([^)]*idempotency_key: str", body)), 2
        )
        self.assertRegex(body, r"(?i)new token or amount needs a new")

    def test_process_pool_example_has_a_main_guard(self):
        self.assertRegex(
            text(IDIOMS), r"ProcessPoolExecutor\(\)[^`]*if __name__ == \"__main__\":"
        )

    def test_worker_lag_signals(self):
        body = flat(OPERATIONS)
        for needle in (
            "head_message_timestamp",
            "XINFO GROUPS",
            "XPENDING",
            "locked_until",
            "/metrics/detailed",
        ):
            self.assertIn(needle, body)
        self.assertRegex(body, r"(?i)thresholds? (are|is) examples?")
        self.assertRegex(body, r"head_message_timestamp > 0")
        self.assertRegex(body, r"(?i)ready messages only")


if __name__ == "__main__":
    unittest.main()
