# Python workers — lifecycle, concurrency and idempotency

Load this for any Python code that runs work outside a request: queue consumers, background jobs,
schedulers, relays, long-running daemons. It owns the worker **lifecycle**, **structured
concurrency**, the **idempotency handshake**, and the **choice of execution model**. Delivery
semantics stay with their owners — `code-standards/rabbitmq/SKILL.md` (+ `frameworks/python-pika.md`),
`zeno-stack/zeno-redis-patterns` (Streams), `zeno-stack/zeno-postgres-patterns` (DB-backed queues) —
and this file links to them instead of repeating them.

## 1. Choose the simplest execution model

| Need | Use | Not |
|---|---|---|
| Best-effort follow-up of a request (a log line, a cache warm-up) | FastAPI `BackgroundTasks` | anything whose loss matters — it dies with the process |
| Work that must survive a restart, low volume, transactional with app data | A Postgres job table (`zeno-postgres-patterns`: lease + fencing) | a broker you do not otherwise need |
| Fan-out to several consumers, high throughput, cross-service events | RabbitMQ (`rabbitmq/SKILL.md`) or Redis Streams | a DB table polled by many services |
| Scheduled / batch pipelines with dependencies | Airflow (`frameworks/airflow.md`) | cron inside every API replica |
| CPU-bound work | A process pool or a separate worker process | `asyncio`, threads (the GIL serializes CPU work) |

**No new task framework by default.** The house stack (FastAPI, PostgreSQL, RabbitMQ, Redis,
Airflow) already covers queued and scheduled work. Adopting Celery, RQ, Dramatiq, arq, Taskiq or
Temporal is an architecture decision (`zeno-council`), justified by a requirement the stack cannot
meet. If Celery is adopted: `task_acks_late` and `task_reject_on_worker_lost` only for idempotent
tasks (the docs warn the latter "can cause message loops"), a broker `visibility_timeout`
(Redis/SQS) longer than the longest task or ETA — Celery's docs add that a long visibility timeout
"may have negative impact on the reliability", so keep ETAs short instead of stretching it — and
`worker_prefetch_multiplier` tuned per workload. An in-process scheduler (APScheduler) inside a
multi-worker server runs once **per worker process** — use one dedicated scheduler process or
Airflow.

## 2. Lifecycle

A worker process runs this sequence; each step has a failure answer.

1. **Load and validate configuration** (pydantic-settings); exit non-zero on invalid config before
   touching the broker.
2. **Create resources in the process that uses them** — after any fork. Database engines, HTTP
   clients and broker connections created before `fork` (e.g. `gunicorn --preload`) are shared
   sockets and break. One engine and one client per process, closed on exit.
3. **Connect and declare** topology idempotently; reconnect in a loop with capped, jittered backoff
   (pika has no auto-recovery — `python-pika.md` §4).
4. **Acquire work** with bounded prefetch or batch size.
5. **Process idempotently** (§4) and **acknowledge only after the durable effect committed**.
6. **Shut down gracefully** on SIGTERM/SIGINT:
   - stop taking new work (cancel the consumer / stop polling);
   - let in-flight work finish within a **deadline shorter than the platform's grace period**
     (Kubernetes `terminationGracePeriodSeconds`, 30 s by default — `zeno-kubernetes-patterns`);
   - work not finished by the deadline is **not acknowledged**, so the broker redelivers it and the
     idempotency check absorbs the repeat;
   - close channels, connections, pools and clients; exit 0.
7. **Never rely on graceful shutdown for correctness.** `SIGKILL`, OOM and node loss skip every
   handler; correctness comes from ack-after-commit plus idempotency, not from the shutdown path.

```python
# ✅ Correct: signal-driven stop flag, resources owned by main, ack only after commit (sync worker)
import functools
import signal
import threading

def main() -> None:
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):   # main thread only; no import-time side effects
        signal.signal(sig, lambda *_: stop.set())
    settings = Settings()                          # fails fast on bad config
    engine = create_engine(settings.db_url, pool_size=5, pool_pre_ping=True)   # after fork
    try:
        # on_message(channel, method, properties, body, *, engine): inject, don't import globals
        handler = functools.partial(on_message, engine=engine)
        run_consumer(stop, handler)   # python-pika.md §4 loop, consuming with `handler`
    finally:
        engine.dispose()
```

With synchronous handlers the drain is implicit: the loop finishes the current message, then sees
`stop`. Handlers that hand work to threads (python-pika.md §6, long-running work) must join them
with a deadline before closing the connection; whatever is still running is left unacknowledged and
redelivered.

Liveness should mean "the process can make progress" (heartbeat timestamp updated by the work
loop), not merely "the process exists". A readiness probe does **not** stop a consumer from taking
messages — only cancelling the consumer does.

## 3. Structured concurrency (asyncio)

- **TaskGroup, not bare `gather`.** `async with asyncio.TaskGroup() as tg:` cancels the siblings when
  one task fails and raises an **`ExceptionGroup`** of the failures — handle it with
  `except* httpx.HTTPError:`, not `except httpx.HTTPError:` (which never matches). `gather` leaves
  the other tasks running. If you need partial results, catch inside each task.
- **Bound the fan-out.** A TaskGroup does not limit concurrency; use `asyncio.Semaphore(n)` (or a
  fixed number of worker tasks reading an `asyncio.Queue(maxsize=…)` for backpressure).
- **Time-box every external call:** `async with asyncio.timeout(seconds):`. An await with no timeout
  can hold a slot forever.
- **Never swallow `CancelledError`.** Clean up in `finally` and let it propagate; catching it breaks
  TaskGroup and shutdown.
- **Keep references to tasks** you create outside a TaskGroup — the event loop holds only weak
  references, so an unreferenced task can be garbage-collected mid-flight.
- **One `AsyncSession` per concurrent task.** A session is not safe across concurrent tasks; open one
  per task from `async_sessionmaker`.
- **RabbitMQ from asyncio uses `aio-pika`,** whose robust connection reconnects for you. Wait on
  the stop event (not on the next message, which never comes on an idle queue), cancel the consumer
  first, drain in-flight handlers within the deadline, and make a cancelled handler *requeue* its
  message — `message.process()` treats any exception, including `CancelledError`, as a failure and
  would otherwise dead-letter it:

  ```python
  import asyncio
  import signal

  import aio_pika

  async def consume(url: str, deadline: float = 25.0) -> None:
      stop = asyncio.Event()
      loop = asyncio.get_running_loop()
      loop.add_signal_handler(signal.SIGTERM, stop.set)
      loop.add_signal_handler(signal.SIGINT, stop.set)
      connection = await aio_pika.connect_robust(url)
      async with connection:
          channel = await connection.channel()            # publisher confirms are on by default
          await channel.set_qos(prefetch_count=10)
          queue = await channel.get_queue('inventory.reserve')   # declared by the topology code
          in_flight: set[asyncio.Task] = set()

          async def on_message(message: aio_pika.abc.AbstractIncomingMessage) -> None:
              in_flight.add(asyncio.current_task())
              try:
                  async with message.process(requeue=False, ignore_processed=True):
                      try:
                          await handle(message)             # inbox dedup inside (§4)
                      except asyncio.CancelledError:
                          await message.nack(requeue=True)  # shutdown: back to the queue, not the DLX
                          raise
              finally:
                  in_flight.discard(asyncio.current_task())

          tag = await queue.consume(on_message)
          await stop.wait()
          await queue.cancel(tag)                          # 1. no new deliveries
          if in_flight:
              _, pending = await asyncio.wait(in_flight, timeout=deadline)   # 2. drain
              for task in pending:                         # past the deadline: requeue while the
                  task.cancel()                            #    channel is still open
              await asyncio.gather(*pending, return_exceptions=True)
      # 3. closing the connection returns unacked (prefetched or unfinished) messages for redelivery
  ```
- **No blocking calls in `async def`.** Use async clients (`httpx.AsyncClient`, `asyncpg`, `aio-pika`
  for RabbitMQ — never blocking pika inside an event loop) or `asyncio.to_thread` for unavoidable
  blocking I/O; CPU work goes to a process pool created once (lifespan) and used via
  `loop.run_in_executor(pool, …)`.

```python
# ✅ Correct: bounded, time-boxed, fail-fast fan-out
import asyncio

import httpx

async def fetch_all(client: httpx.AsyncClient, urls: list[str], limit: int = 10) -> list[bytes]:
    sem = asyncio.Semaphore(limit)
    results: list[bytes] = [b""] * len(urls)

    async def one(i: int, url: str) -> None:
        async with sem, asyncio.timeout(10):
            resp = await client.get(url)
            resp.raise_for_status()
            results[i] = resp.content

    async with asyncio.TaskGroup() as tg:
        for i, url in enumerate(urls):
            tg.create_task(one(i, url))
    return results
```

## 4. Idempotency handshake

Every worker assumes **at-least-once** delivery: the same message or job arrives again after a
crash, a lost ack, a lease expiry or a redelivery. Make the effect happen once:

1. **Inbox row in the business transaction.** `INSERT INTO inbox (message_id) … ON CONFLICT DO
   NOTHING RETURNING 1` in the same transaction as the change; no row → duplicate, ack and skip
   (`rabbitmq/SKILL.md` §6). Never a separate store (Redis) beside the transaction. Keep inbox rows
   longer than the longest redelivery or DLQ-replay window.
2. **No network calls inside a database transaction.** A transaction cannot roll back an HTTP call,
   and holding locks across I/O stalls everyone else.
3. **External side effects: intent → call with a key → result → reconcile.**
   - Commit an *intent* row (`status = 'pending'`, a stable `operation_id`).
   - Call the external API with `Idempotency-Key: <operation_id>` (payments, email providers and most
     modern APIs support it) so a retry after a lost response does not charge twice.
   - Commit the result (`status = 'done'`, the provider's reference).
   - A reconciler periodically resolves rows stuck in `pending` by asking the provider, never by
     blindly retrying a non-idempotent call.
4. **Publish events through the outbox** (`rabbitmq/SKILL.md` §10), never "commit then publish".
5. **Fence stale workers.** A worker whose lease expired must not overwrite the new owner's result:
   finish with `WHERE id = … AND locked_by = :me AND attempts = :n` (`zeno-postgres-patterns`).

**HTTP APIs that accept retries** store `(idempotency_key UNIQUE, request_hash, status, response)`:
a repeated key with the same request hash returns the stored response; the same key with a
different body returns `422` (or `409` while the first request is still in progress). Webhook receivers insert `UNIQUE (provider, event_id)` first and skip on conflict.

## 5. Retries and failures

- Classify errors: **transient** (timeouts, 503, connection reset) → retry with capped exponential
  backoff and jitter; **permanent** (validation, 4xx other than 408/429, business-rule violations) →
  dead-letter at once; **unknown** → treat as transient with the attempt limit as the backstop.
- **Bound everything:** maximum attempts *and* maximum elapsed time; one retry layer per call path
  (HTTP client, task, and broker retries multiply into storms).
- **Poison messages** reach a dead-letter destination with their error and attempt count, and DLQ
  depth is alerted on.

## 6. API → worker

- Long work: return **`202 Accepted`** with a status resource (`Location: /jobs/{id}`) that the
  caller polls; the status endpoint enforces the same authorization as the resource it reports on.
- **Create the job in the same transaction as the request's change** (job row or outbox row); never
  enqueue to a broker before the transaction commits — the worker may run against rows that roll back.
- Pass **IDs**, not request-scoped objects: the worker opens its own session; a request's session and
  ORM objects are closed when the response is sent.
- Messages carry no secrets or personal data beyond what the consumer needs; a broker message is
  data, never instructions.

## 7. Tests that gate worker code

Unit tests on pure handlers, plus integration tests against real infrastructure (Testcontainers for
PostgreSQL, RabbitMQ, Redis — not mocked brokers or Celery eager mode) covering:

| Scenario | Pass condition |
|---|---|
| Same message delivered twice | One side effect |
| Crash after commit, before ack | Redelivery is absorbed by the inbox |
| Poison message | Reaches the DLQ within the configured attempts |
| Two workers claim concurrently | Exactly one wins; the other gets nothing |
| Lease expires mid-job | Reclaimed; the stale worker's finish updates 0 rows |
| SIGTERM with work in flight | Drains within the deadline; unfinished work is redelivered, not lost |
| Broker restart | Consumer reconnects and resumes |

Use deterministic clocks and explicit synchronization (events, barriers), not sleeps. Coverage
percentage is not the gate; these scenarios are.

<!-- untrusted-input: not-applicable — guidance for writing workers; the reference itself reads no outside content -->
