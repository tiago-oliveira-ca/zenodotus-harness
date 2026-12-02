"""Regression tests for the Python Workers audit fixes (FEAT-workers-remediation, 2026-12-02).

Each test pins one corrected worked example so an agent copying it no longer loses or duplicates
messages. Facts come from the reviewers' quoted official docs (rabbitmq.com/docs/dlx,
quorum-queues, confirms, connections; pika FAQ; redis.io streams; postgresql.org locking).
"""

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


if __name__ == "__main__":
    unittest.main()
