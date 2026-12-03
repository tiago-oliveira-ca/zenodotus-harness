Concrete pika/Python implementations of the broker-level standards in `../SKILL.md` — read that
file first. Section numbers below mirror `../SKILL.md`'s numbering so you can cross-reference
"the concept is in SKILL.md §X, the pika code for it is in this file's §X."

---

## §2. Exchange Types

### Direct Exchange — Point-to-Point / Task Distribution

```python
# ✅ Correct: direct exchange for command dispatch
channel.exchange_declare(
    exchange='payments.commands',
    exchange_type='direct',
    durable=True,
)
channel.queue_bind(
    queue='payments.charge',
    exchange='payments.commands',
    routing_key='charge',
)
```

### Topic Exchange — Event Broadcasting with Selective Routing

```python
# ✅ Correct: topic exchange for event routing with wildcards
channel.exchange_declare(
    exchange='orders.events',
    exchange_type='topic',
    durable=True,
)
# Bind: receive all order events
channel.queue_bind(
    queue='audit.orders',
    exchange='orders.events',
    routing_key='orders.#',           # any word after orders.*
)
# Bind: receive only order.created events
channel.queue_bind(
    queue='inventory.reserve',
    exchange='orders.events',
    routing_key='orders.order.created',
)
```

### Fanout Exchange — Broadcast

```python
# ✅ Correct: fanout for broadcast notifications
channel.exchange_declare(
    exchange='cache.invalidation',
    exchange_type='fanout',
    durable=True,
)
```

### Headers Exchange — Attribute-Based Routing

```python
# ✅ Correct: headers exchange for custom metadata routing
channel.queue_bind(
    queue='priority.orders',
    exchange='orders.routing',
    routing_key='',
    arguments={'x-match': 'all', 'priority': 'high', 'region': 'eu'},
)
```

### Exchange-to-Exchange Bindings

```python
# ✅ Correct: compose routing topology via e2e bindings
channel.exchange_bind(
    destination='notifications.fanout',
    source='orders.events',
    routing_key='orders.order.created',
)
```

---

## §3. Queue Design

```python
# ✅ Correct: declare a quorum queue (recommended default)
channel.queue_declare(
    queue='inventory.reserve',
    durable=True,
    arguments={
        'x-queue-type': 'quorum',
        'x-dead-letter-exchange': 'inventory.reserve.dlx',
        'x-dead-letter-strategy': 'at-least-once',
        'x-overflow': 'reject-publish',   # with a length limit, publishers get nacks, not silent drops
        'x-max-length': 100_000,          # the limit reject-publish acts on
    }
)
# No x-message-ttl on work queues: TTL (and the quorum default overflow drop-head) discards
# unprocessed work silently. Full retry/DLQ arguments: §7.

# ✅ Correct: stream queue for replay / high-throughput fan-out
channel.queue_declare(
    queue='audit.events',
    durable=True,
    arguments={
        'x-queue-type': 'stream',
        'x-max-length-bytes': 10_737_418_240,   # 10 GB stream retention
    }
)

# ❌ Wrong: classic non-durable queue in production — messages lost on restart
channel.queue_declare(queue='orders', durable=False)
```

Single Active Consumer:

```python
arguments={'x-single-active-consumer': True}
```

---

## §4. Connections & Channels

pika 1.x `BlockingConnection` / `SelectConnection` objects are **not thread-safe**: a connection
and its channels are confined to the thread that created them. The only safe cross-thread call is
`connection.add_callback_threadsafe(callback)` (pika FAQ). Publishers and consumers use **separate
connections**, so publisher flow control (memory/disk alarms) cannot stall consumer acks
(rabbitmq.com/docs/connections). Check your pinned pika version: newer pika docs describe a
different, thread-safe `Connection` class.

```python
# ✅ Correct: separate connections for publishing and consuming, each owned by one thread
import os
import pika

def params() -> pika.ConnectionParameters:
    return pika.ConnectionParameters(
        host='rabbitmq',
        credentials=pika.PlainCredentials('app_user', os.environ['RABBITMQ_PASSWORD']),
        heartbeat=60,
        blocked_connection_timeout=300,
    )

pub_conn  = pika.BlockingConnection(params())   # used only by the publishing thread
cons_conn = pika.BlockingConnection(params())   # used only by the consuming thread
pub_channel  = pub_conn.channel()
cons_channel = cons_conn.channel()

# ❌ Wrong: one connection shared by threads, "one channel per thread" — corrupts frames in pika 1.x

# ❌ Wrong: new connection per message publish
def publish_event(event):
    conn = pika.BlockingConnection(...)   # expensive! opens TCP + TLS each time
    conn.channel().basic_publish(...)
    conn.close()
```

### Connection Resilience

pika has no automatic recovery. The consumer runs in a loop that reconnects, redeclares its
topology and QoS, and resumes; a publisher treats any publish in flight at disconnect as unknown
and republishes it with the **same `message_id`** (consumers deduplicate).

```python
# ✅ Correct: consume loop that survives broker restarts and network loss
import random
import time
import pika

def run_consumer(stop: "threading.Event", on_message) -> None:   # handler: §6 / §7
    delay = 1
    while not stop.is_set():
        conn = None
        try:
            conn = pika.BlockingConnection(params())
            channel = conn.channel()
            channel.confirm_delivery()              # the DLQ publish in §7 raises instead of losing
            declare_topology(channel)               # idempotent declarations
            channel.basic_qos(prefetch_count=10)
            channel.basic_consume(queue='inventory.reserve', on_message_callback=on_message)
            delay = 1
            while not stop.is_set():
                conn.process_data_events(time_limit=1)   # returns so `stop` is checked
            channel.stop_consuming()
        except (pika.exceptions.AMQPConnectionError,   # incl. StreamLostError, ConnectionClosedByBroker
                pika.exceptions.AMQPChannelError):     # incl. ChannelClosedByBroker (consumer_timeout),
                                                       # NackError/UnroutableError from the DLQ publish
            if stop.wait(delay + random.random()):  # backoff with jitter; wakes at once on SIGTERM
                break
            delay = min(delay * 2, 30)
        finally:
            if conn is not None and conn.is_open:
                conn.close()                        # unacked deliveries return to the queue
```

---

## §5. Message Publishing

### Persistent Messages

```python
# ✅ Correct: persistent delivery mode — survives broker restart
channel.basic_publish(
    exchange='orders.events',
    routing_key='orders.order.created',
    body=json.dumps(event_payload).encode(),
    properties=pika.BasicProperties(
        delivery_mode=pika.DeliveryMode.Persistent,   # 2 = persistent
        content_type='application/json',
        content_encoding='utf-8',
        message_id=str(uuid.uuid4()),          # unique ID for idempotency
        correlation_id=str(request_id),        # trace parent
        timestamp=int(time.time()),
        headers={
            'event_type': 'OrderCreated',
            'schema_version': '1.0',
            'source_service': 'orders-service',
        },
    ),
)

# ❌ Wrong: non-persistent (transient) message in a durable queue offers no guarantees
properties=pika.BasicProperties(delivery_mode=1)   # transient = data lost on restart
```

### Publisher Confirms

```python
# ✅ Correct: publisher confirms for at-least-once delivery guarantee
channel.confirm_delivery()

try:
    channel.basic_publish(
        exchange='orders.events',
        routing_key='orders.order.created',
        body=payload,
        properties=pika.BasicProperties(delivery_mode=2),
        mandatory=True,   # broker returns unroutable messages instead of silently dropping
    )
except pika.exceptions.UnroutableError:
    logger.error('Message returned — no queue bound to routing key')
    raise   # never swallow: the message was not delivered; the caller retries or keeps it in the outbox
except pika.exceptions.NackError:
    logger.error('Broker NACKed the message')
    raise   # not delivered; republish later with the same message_id
```

---

## §6. Consumer Best Practices

### Manual Acknowledgment

```python
# ✅ Correct: manual ack — acknowledge only after successful processing
def on_message(channel, method, properties, body):
    try:
        event = json.loads(body)
        process_event(event)                          # idempotent business logic
        channel.basic_ack(delivery_tag=method.delivery_tag)

    except PermanentError as exc:
        logger.error('Permanent failure, dead-lettering', exc_info=exc)
        publish_to_dlq(channel, properties, body)     # §7: explicit, confirmed
        channel.basic_ack(delivery_tag=method.delivery_tag)

    except Exception as exc:                          # transient AND unknown errors
        logger.warning('Processing failed, scheduling a delayed retry', exc_info=exc)
        channel.basic_nack(delivery_tag=method.delivery_tag, requeue=False)  # → retry queue (§7)

# Do not use requeue=True for retries: it redelivers at once (a hot loop during an outage) and, on
# RabbitMQ 4.x quorum queues, counts toward the default delivery limit of 20. Use it only to hand a
# message back on shutdown. An uncaught exception in a BlockingConnection callback ends the consume
# loop, so the catch-all above is required.

channel.basic_consume(
    queue='inventory.reserve',
    on_message_callback=on_message,
    auto_ack=False,          # ❌ Never True in production
)

# ❌ Wrong: auto-ack drops messages on consumer crash mid-processing
channel.basic_consume(queue='inventory.reserve', on_message_callback=process, auto_ack=True)
```

### Prefetch Count (QoS)

```python
# ✅ Correct: set prefetch before consuming
channel.basic_qos(prefetch_count=10)   # consumer-level, recommended
```

### Long-running work

A `BlockingConnection` callback runs on the I/O thread. Work longer than the heartbeat window stops
heartbeats, and work longer than `consumer_timeout` (30 minutes by default) makes the broker close
the channel; either way the message is redelivered and processed again. Hand long work to a worker
thread and acknowledge from it through `add_callback_threadsafe`:

```python
# ✅ Correct: long work off the I/O thread; ack scheduled back onto it
import functools
import threading

def on_message(channel, method, properties, body):
    def work():
        try:
            handle(properties, body)
            done = functools.partial(channel.basic_ack, delivery_tag=method.delivery_tag)
        except Exception:
            # same bounded-retry / give-up decision as §7, run back on the I/O thread
            done = functools.partial(on_failure, channel, method, properties, body)
        try:
            channel.connection.add_callback_threadsafe(done)   # the only safe cross-thread call
        except pika.exceptions.ConnectionWrongStateError:
            pass   # connection closed meanwhile: the broker redelivers; the inbox dedups (§6)
    threading.Thread(target=work, daemon=True).start()
```

### Idempotency

Record the `message_id` in an **inbox table in the same database transaction** as the business
change, guarded by its primary key. A Redis set beside a DB transaction is not atomic with it: if
the commit fails after the set write, the redelivery is skipped and the message is lost.

```sql
CREATE TABLE inbox (
    message_id  text PRIMARY KEY,
    received_at timestamptz NOT NULL DEFAULT now()
);  -- retention job: delete rows older than the longest DLQ replay window
```

```python
# ✅ Correct: dedup and business change commit together; ack only after commit
def process_event(channel, method, properties, body):
    message_id = properties.message_id
    if not message_id:
        publish_to_dlq(channel, properties, body)    # cannot be deduplicated
        channel.basic_ack(delivery_tag=method.delivery_tag)
        return
    with db.transaction():
        first_time = db.execute(
            'INSERT INTO inbox (message_id) VALUES (:id) '
            'ON CONFLICT (message_id) DO NOTHING RETURNING 1', id=message_id,
        ).first()
        if first_time:
            apply_business_logic(json.loads(body))
    channel.basic_ack(delivery_tag=method.delivery_tag)   # duplicate or done: either way ack
```

---

## §7. Dead Letter Exchanges & Retry Pattern

Two RabbitMQ facts shape this topology (rabbitmq.com/docs/dlx, /docs/quorum-queues):
- A queue's `x-dead-letter-routing-key` replaces the message's routing key, so
  `basic_nack(requeue=False)` always routes to that queue's `x-dead-letter-routing-key`. A consumer cannot choose
  "retry" for one failure and "dead" for another by nacking; the give-up path must publish to the
  DLQ explicitly.
- Quorum-queue dead-lettering is **at-most-once by default**. Set
  `x-dead-letter-strategy: at-least-once` (which requires `x-overflow: reject-publish`) on every
  queue that dead-letters, or a retry hop can drop the message.

### Topology

```python
# ✅ Correct: main → (nack) → retry queue (TTL) → main ... → explicit publish to DLQ at the limit
AT_LEAST_ONCE = {
    'x-queue-type': 'quorum',
    'x-dead-letter-strategy': 'at-least-once',
    'x-overflow': 'reject-publish',        # publishers get a nack instead of silent drop-head
}

def declare_queue_with_dlx(channel, queue_name, exchange_name, routing_key, retry_delay_ms=30_000):
    dlx_exchange = f'{queue_name}.dlx'
    dlq_name     = f'{queue_name}.dlq'
    retry_queue  = f'{queue_name}.retry'

    channel.exchange_declare(exchange=dlx_exchange, exchange_type='direct', durable=True)

    # Dead Letter Queue — reached only by an explicit, confirmed publish (see give-up below)
    channel.queue_declare(queue=dlq_name, durable=True, arguments={'x-queue-type': 'quorum'})
    channel.queue_bind(queue=dlq_name, exchange=dlx_exchange, routing_key='dead')

    # Retry queue: holds a failed message for retry_delay_ms, then dead-letters it back to main
    channel.queue_declare(queue=retry_queue, durable=True, arguments={
        **AT_LEAST_ONCE,
        'x-message-ttl': retry_delay_ms,
        'x-dead-letter-exchange': exchange_name,
        'x-dead-letter-routing-key': routing_key,
    })
    channel.queue_bind(queue=retry_queue, exchange=dlx_exchange, routing_key='retry')

    # Main queue: every nack(requeue=False) goes to the retry queue (the key is fixed per queue)
    channel.queue_declare(queue=queue_name, durable=True, arguments={
        **AT_LEAST_ONCE,
        'x-dead-letter-exchange': dlx_exchange,
        'x-dead-letter-routing-key': 'retry',
        'x-delivery-limit': 20,   # backstop; 20 is also the RabbitMQ 4.x default
        'x-max-length': 100_000,  # the limit reject-publish acts on
    })
```

No `x-message-ttl` on work queues by default, and no length limit without
`x-overflow: reject-publish`: TTL and the quorum default `drop-head` discard unprocessed work silently. Add a TTL only for data that genuinely
expires; bound backlog with `x-overflow: reject-publish` so publishers see the pressure.

### Bounded retries and the give-up path

```python
# ✅ Correct: fixed-delay retries, counted once per cycle, then an explicit publish to the DLQ
MAIN_QUEUE = 'inventory.reserve'   # the queue this consumer reads
MAX_RETRIES = 4   # one TTL tier (30s). For true backoff declare one retry queue per delay tier
                  # (`.retry.5s`, `.retry.30s`, …) and publish to the tier, then ack.

def on_message(channel, method, properties, body):
    attempts = rejections_from_main(properties.headers, MAIN_QUEUE)
    redeliveries = (properties.headers or {}).get('x-delivery-count', 0)   # set by quorum queues
    if redeliveries >= 15:
        # A message that crashes the consumer is never nacked; give up before x-delivery-limit,
        # whose dead-lettering cycle (no rejection) RabbitMQ may drop as a loop.
        publish_to_dlq(channel, properties, body)
        channel.basic_ack(delivery_tag=method.delivery_tag)
        return
    try:
        process_message(json.loads(body))
        channel.basic_ack(delivery_tag=method.delivery_tag)
    except Exception:
        logger.warning('Processing failed', attempts=attempts, exc_info=True)
        on_failure(channel, method, properties, body)

def on_failure(channel, method, properties, body):
    # One place decides retry vs give-up; §6's long-work example schedules it on the I/O thread.
    if rejections_from_main(properties.headers, MAIN_QUEUE) >= MAX_RETRIES:
        publish_to_dlq(channel, properties, body)
        channel.basic_ack(delivery_tag=method.delivery_tag)
    else:
        channel.basic_nack(delivery_tag=method.delivery_tag, requeue=False)   # → retry queue

def publish_to_dlq(channel, properties, body):
    # The consuming channel is in confirm mode (run_consumer calls channel.confirm_delivery()), so
    # this raises NackError/UnroutableError instead of losing the message; the ack then never runs.
    # Publishing on the consumer's channel is a deliberate exception to "separate connections":
    # DLQ traffic is rare, and the message must not be acked unless the DLQ stored it.
    channel.basic_publish(exchange=f'{MAIN_QUEUE}.dlx', routing_key='dead', body=body,
                          properties=properties, mandatory=True)

def rejections_from_main(headers: dict | None, main_queue: str) -> int:
    # x-death keeps one entry per {queue, reason}; each cycle adds `rejected` (main) and
    # `expired` (retry). Count only the main queue's rejections.
    for death in (headers or {}).get('x-death', []):
        if death.get('queue') == main_queue and death.get('reason') == 'rejected':
            return int(death.get('count', 1))
    return 0
```

---

## §8. Security — Secrets Management

```python
# ✅ Correct: read credentials from environment / secrets manager
import os
credentials = pika.PlainCredentials(
    username=os.environ['RABBITMQ_USER'],
    password=os.environ['RABBITMQ_PASSWORD'],   # injected by Vault / K8s secret
)

# ❌ Wrong: hardcoded credentials
credentials = pika.PlainCredentials('admin', 'admin')
```

---

## §9. High Availability & Clustering — Quorum Queues

```python
# ✅ Always use quorum queues for HA data safety
channel.queue_declare(
    queue='payments.charge',
    durable=True,
    arguments={
        'x-queue-type': 'quorum',
        'x-quorum-initial-group-size': 3,    # replicate to all 3 nodes
    }
)

# ❌ Wrong: classic mirrored queues — deprecated, removed in RabbitMQ 4.x
arguments={'x-ha-policy': 'all'}
```

---

## §10. Architectural Patterns — Outbox Pattern Relay (at-least-once)

The outbox makes the state change and the event atomic; the relay then delivers each row
**at least once**. A row is marked published only after the broker confirms it, and network I/O
never runs while the claiming transaction holds row locks. Consumers deduplicate on `message_id`
(§6), which the relay sets to the outbox row id.

```sql
CREATE TABLE outbox (
    id            uuid PRIMARY KEY,
    aggregate_id  text NOT NULL,
    event_type    text NOT NULL,
    payload       jsonb NOT NULL,
    status        text NOT NULL DEFAULT 'PENDING',   -- PENDING | PUBLISHED | FAILED
    claimed_by    text,
    claimed_at    timestamptz,
    attempts      bigint NOT NULL DEFAULT 0,
    last_error    text,
    created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX outbox_pending ON outbox (created_at) WHERE status = 'PENDING';
-- retention: delete PUBLISHED rows older than N days, in batches
```

```python
# ✅ Correct: write the state change and the outbox row in one transaction
with db.transaction():
    order = create_order(payload)
    db.execute(
        'INSERT INTO outbox (id, aggregate_id, event_type, payload) VALUES (:id, :agg, :evt, :p)',
        id=uuid4(), agg=str(order.id), evt='OrderCreated', p=json.dumps(order.to_dict()),
    )

# ✅ Correct: relay — claim (short txn) → publish with confirms → mark (short txn)
channel.confirm_delivery()   # once, at channel setup
MAX_ATTEMPTS = 10           # handled broker failure at/after this attempt: FAILED + alert

def relay_once(worker_id: str, stale_after: str = '5 minutes') -> None:
    with db.transaction():   # 1. claim; commits before any network I/O
        rows = db.query(
            "UPDATE outbox SET claimed_by = :me, claimed_at = now(), attempts = attempts + 1 "
            "WHERE id IN (SELECT id FROM outbox "
            "  WHERE status = 'PENDING' AND (claimed_at IS NULL OR claimed_at < now() - CAST(:stale AS interval)) "
            "  ORDER BY created_at LIMIT 100 FOR UPDATE SKIP LOCKED) "
            "RETURNING id, event_type, payload, attempts",
            me=worker_id, stale=stale_after)
    for row in rows:         # 2. publish; each call returns only after the broker's confirm
        try:
            channel.basic_publish(
                exchange='orders.events', routing_key=f'orders.{row.event_type.lower()}',
                body=json.dumps(row.payload).encode(), mandatory=True,   # jsonb arrives as a dict
                properties=pika.BasicProperties(delivery_mode=2, message_id=str(row.id)),
            )
        except (pika.exceptions.NackError, pika.exceptions.UnroutableError) as exc:
            with db.transaction():   # give up after MAX_ATTEMPTS; FAILED rows are alerted on
                result = db.execute("UPDATE outbox SET last_error = :e, "
                           "status = CASE WHEN attempts >= :max THEN 'FAILED' ELSE status END "
                           "WHERE id = :id AND claimed_by = :me AND attempts = :claim_attempt "
                           "AND status = 'PENDING'", e=str(exc), max=MAX_ATTEMPTS,
                           id=row.id, me=worker_id, claim_attempt=row.attempts)
                if result.rowcount == 0:
                    log.warning("outbox claim lost", id=str(row.id))
            continue         # still PENDING below the limit; reclaimed after `stale_after`
        with db.transaction():   # 3. mark only this worker's confirmed row
            result = db.execute("UPDATE outbox SET status = 'PUBLISHED' WHERE id = :id AND claimed_by = :me "
                       "AND attempts = :claim_attempt AND status = 'PENDING'",
                       id=row.id, me=worker_id, claim_attempt=row.attempts)
            if result.rowcount == 0:
                log.warning("outbox claim lost", id=str(row.id))
```

Each claim increments `attempts`, which acts as its generation; both outcome updates also require
the worker ID and pending status. Treat a zero-row update as a lost claim or terminal row and
record it. Never reset `attempts` while older workers may still run. Fencing updates cannot stop a
stale worker from publishing; consumers must still deduplicate.

A crash between steps 2 and 3 republishes the row after `stale_after`; consumers drop the
duplicate by `message_id`. Ordering is best effort per relay; consumers that need order check the
aggregate version. `FAILED` rows need an alert and a human. Repeated crashes can leave a row
PENDING beyond `MAX_ATTEMPTS`: monitor expired claims and implement a concurrency-safe recovery
policy if bounded crash retries are required; the caught-error limit alone does not enforce one.

---

## §11. Observability & Monitoring

### OpenTelemetry Tracing

```python
from opentelemetry import trace
from opentelemetry.propagate import inject

tracer = trace.get_tracer(__name__)

# ✅ Publisher: inject trace context into message headers
def publish_event(channel, event):
    headers = {}
    with tracer.start_as_current_span('rabbitmq.publish'):
        inject(headers)   # adds traceparent, tracestate to headers dict
        channel.basic_publish(
            exchange='orders.events',
            routing_key='orders.order.created',
            body=json.dumps(event).encode(),
            properties=pika.BasicProperties(
                delivery_mode=2,
                message_id=str(uuid.uuid4()),
                headers=headers,
            ),
        )

# ✅ Consumer: extract and continue trace
from opentelemetry.propagate import extract

def on_message(channel, method, properties, body):
    context = extract(properties.headers or {})
    with tracer.start_as_current_span('rabbitmq.consume', context=context):
        process_event(json.loads(body))
        channel.basic_ack(delivery_tag=method.delivery_tag)
```

### Logging Standards

```python
# ✅ Structured log on every message lifecycle event
import structlog

log = structlog.get_logger()

def on_message(channel, method, properties, body):
    log.info(
        'message.received',
        queue=method.routing_key,
        message_id=properties.message_id,
        correlation_id=properties.correlation_id,
        delivery_tag=method.delivery_tag,
        redelivered=method.redelivered,
    )
```
