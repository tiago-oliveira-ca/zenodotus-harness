---
name: rabbitmq
description: >
  Production-grade RabbitMQ standards covering exchange types, queue design (quorum/stream),
  message reliability, acknowledgments, dead-letter exchanges, retry patterns, security (TLS,
  vhosts, RBAC), observability, and architectural patterns (Saga, Outbox, CQRS). Use whenever
  writing, reviewing, or designing RabbitMQ messaging code or broker configuration. Trigger
  on: "RabbitMQ", "message queue", "AMQP", "publish a message", "consumer group", "dead
  letter queue", "retry pattern", "exchange setup", "quorum queue", or any messaging
  broker question involving RabbitMQ.
---

<!-- untrusted-input: not-applicable — Prometheus metrics scrape configuration; the skill reads no outside content -->

# RabbitMQ Code Standards & Best Practices

As an AI assistant, you must adhere strictly to the following RabbitMQ development best practices when generating, reviewing, or refactoring messaging code and broker configuration.

**This skill is broker- and protocol-level, not client-library-specific.** Every rule below
applies identically whether the consumer/producer is written in Python, Java, Go, or Node.js —
only the client-library syntax differs. Code samples use short language-neutral pseudocode to
express the AMQP concept (exchange declarations, queue arguments, ack/nack semantics, message
properties). For a concrete, fully-worked Python implementation using `pika`, see
`frameworks/python-pika.md` — it mirrors this file's section structure section-for-section.

**Kafka work is out of scope here.** This skill is authoritative for AMQP-specific
mechanics (idempotent consumers via `message_id` + an inbox row in the business transaction, manual-ack/DLX retry
topology). For Kafka's own model — per-partition ordering, schema-registry
compatibility, consumer-driven contract testing — see the Kafka event-driven testing
section of `../python/references/ddd-tdd-bdd-workflow.md`.

---

## 1. Naming Conventions

Consistent, descriptive names make broker topology understandable without inspecting code.

| Object | Convention | Example |
|---|---|---|
| Exchanges | `snake_case`, dot-separated domain | `orders.events`, `payments.commands` |
| Queues | `snake_case`, `<service>.<action>` | `inventory.reserve`, `email.notifications` |
| Dead Letter Exchange | `<queue>.dlx` (one per work queue) | `inventory.reserve.dlx` |
| Dead Letter Queue | `<queue>.dlq` | `inventory.reserve.dlq` |
| Retry Queue | `<queue>.retry` (one delay tier) or `<queue>.retry.<delay>` (one per tier) | `inventory.reserve.retry`, `inventory.reserve.retry.30s` |
| Routing Keys | `<domain>.<entity>.<event>` (dot-notation) | `orders.order.created`, `payments.payment.failed` |
| Virtual Hosts | `/<env>/<app>` or `/<team>` | `/production/orders`, `/staging/payments` |
| Consumers | `<service>-<queue>-consumer` | `inventory-reserve-consumer` |

**Key Rules:**

- **All lowercase with dots or underscores** — no camelCase, no spaces.
- **Be explicit** — names must describe the purpose without reading source code.
- **Include the domain** — prefix queue and exchange names with the owning domain/service.
- **Never use the default exchange in production** — always declare and use named exchanges.

---

## 2. Exchange Types

Choose the exchange type that matches your routing semantics exactly.
*(pika implementation: `frameworks/python-pika.md` §2)*

### Direct Exchange — Point-to-Point / Task Distribution

Routes messages to queues whose binding key **exactly** matches the routing key.

```
# ✅ Correct: direct exchange for command dispatch
declare_exchange(name="payments.commands", type=direct, durable=true)
bind_queue(queue="payments.charge", exchange="payments.commands", routing_key="charge")
```

**Use when:** Sending a specific command to one known queue. Task queues where N consumers compete for work.

### Topic Exchange — Event Broadcasting with Selective Routing

Routes messages based on **wildcard pattern matching** on the routing key (`*` = one word, `#` = zero or more).

```
# ✅ Correct: topic exchange for event routing with wildcards
declare_exchange(name="orders.events", type=topic, durable=true)

# Bind: receive all order events
bind_queue(queue="audit.orders", exchange="orders.events", routing_key="orders.#")

# Bind: receive only order.created events
bind_queue(queue="inventory.reserve", exchange="orders.events", routing_key="orders.order.created")
```

**Use when:** Event-driven microservices, pub/sub with service-specific filtering.

### Fanout Exchange — Broadcast

Routes messages to **all bound queues**, ignoring routing keys entirely.

```
# ✅ Correct: fanout for broadcast notifications
declare_exchange(name="cache.invalidation", type=fanout, durable=true)
```

**Use when:** Cache invalidation, real-time notifications, log pipelines. **Avoid** if any selective filtering is needed — use topic instead.

### Headers Exchange — Attribute-Based Routing

Routes based on **message header attributes** rather than routing key.

```
# ✅ Correct: headers exchange for custom metadata routing
bind_queue(
    queue="priority.orders",
    exchange="orders.routing",
    routing_key="",
    arguments={x-match: all, priority: high, region: eu},
)
```

**Use when:** Routing decisions depend on multiple orthogonal attributes; routing key does not capture all required dimensions.

### Exchange-to-Exchange Bindings

Bind exchanges to other exchanges to build complex, reusable routing topologies without duplicating bindings.

```
# ✅ Correct: compose routing topology via e2e bindings
bind_exchange(
    destination="notifications.fanout",
    source="orders.events",
    routing_key="orders.order.created",
)
```

---

## 3. Queue Design

*(pika implementation: `frameworks/python-pika.md` §3)*

### Queue Types

| Type | Use When | Notes |
|---|---|---|
| **Quorum Queue** | Any production workload requiring durability | Modern default; Raft-based replication, data-safe |
| **Classic Queue** | Transient, exclusive or single-node queues | Non-replicated since 4.0 (mirroring removed); durable classic queues remain supported, non-durable non-exclusive ones are deprecated in 4.3 |
| **Stream Queue** | High-throughput, replay, multi-consumer fan-out at scale | Append-only log; consumers can re-read from any offset |

```
# ✅ Correct: declare a quorum queue (recommended default)
declare_queue(
    name="inventory.reserve",
    durable=true,
    arguments={
        x-queue-type: quorum,
        x-dead-letter-exchange: "inventory.reserve.dlx",
        x-dead-letter-strategy: at-least-once,   # quorum default is at-most-once
        x-overflow: reject-publish,              # required by at-least-once
        x-max-length: 100_000,                   # the limit reject-publish acts on (publishers get nacks)
        x-delivery-limit: 20,                    # explicit; also the RabbitMQ 4.x default
    }
)
# Work queues get no x-message-ttl by default, and a length limit only with reject-publish: TTL and
# the quorum default overflow `drop-head` discard unprocessed work silently. Add a TTL only for data that
# genuinely expires.

# ✅ Correct: stream queue for replay / high-throughput fan-out
declare_queue(
    name="audit.events",
    durable=true,
    arguments={
        x-queue-type: stream,
        x-max-length-bytes: 10_737_418_240,   # 10 GB stream retention
    }
)

# ❌ Wrong: classic non-durable queue in production — messages lost on restart
declare_queue(name="orders", durable=false)
```

### Queue Configuration Rules

- **Always declare queues as `durable=true`** for any production workload.
- **Always set `x-dead-letter-exchange`** on every workqueue — unprocessable messages must go somewhere inspectable.
- **Dead-letter at least once:** every quorum queue that dead-letters sets `x-dead-letter-strategy: at-least-once` and `x-overflow: reject-publish`.
- **Bound backlog without dropping work:** use `x-overflow: reject-publish` (publishers get nacks) with a length limit; set `x-message-ttl` only for data that genuinely expires — `drop-head` and TTL silently discard work.
- **Keep queues short** — large queues cause RabbitMQ to page messages to disk, severely degrading throughput.
- **Prefer many short queues over one giant queue** — parallelism is easier and failure impact is smaller.
- **Enable Single Active Consumer** when per-queue ordering matters — ordering holds only on the happy path; requeue, delayed retry and redelivery reorder messages, so consumers that need order check a per-entity version:

```
arguments={x-single-active-consumer: true}
```

---

## 4. Connections & Channels

*(pika implementation: `frameworks/python-pika.md` §4)*

### Core Rules

- **Reuse TCP connections** — opening a new connection per operation incurs a significant handshake cost.
- **Use separate connections for publishers and consumers** — publisher flow control (memory/disk alarms) then cannot stall consumer acks.
- **Threading follows the client library.** Many clients (pika 1.x among them) confine a connection *and* its channels to one thread; cross-thread work goes through the library's thread-safe hand-off (pika: `add_callback_threadsafe`). Never share a channel across threads.

```
# ✅ Correct: separate connections for publishing and consuming
params = (host="rabbitmq", credentials=(user="app_user", password=env("RABBITMQ_PASSWORD")),
          heartbeat=60, blocked_connection_timeout=300)
pub_connection  = open_connection(params)   # publisher thread only
cons_connection = open_connection(params)   # consumer thread only
pub_channel  = pub_connection.open_channel()
cons_channel = cons_connection.open_channel()

# ❌ Wrong: new connection per message publish
function publish_event(event):
    conn = open_connection(...)   # expensive! opens TCP + TLS each time
    conn.open_channel().publish(...)
    conn.close()
```

### Connection Resilience

Clients without automatic recovery (pika) need a consume loop that reconnects, redeclares topology
and QoS, and resumes. Publishes in flight at a disconnect have an unknown outcome: republish them
with the same `message_id` and let consumers deduplicate.

```
# ✅ Correct: consume loop that survives broker restarts and network loss
function run_consumer(stop):
    delay = 1
    while not stop:
        try:
            conn = open_connection(params); channel = conn.open_channel()
            channel.enable_publisher_confirms()          # the DLQ publish (§7) must fail loudly
            declare_topology(channel); channel.set_qos(prefetch_count=10)
            consume(channel, queue="inventory.reserve", handler=on_message)   # until stop or error
        catch (ConnectionError, ChannelError):            # channel errors too: consumer_timeout, nacks
            sleep(delay + random()); delay = min(delay * 2, 30)
        finally:
            close(conn)                                   # unacked deliveries return to the queue
```

---

## 5. Message Publishing

*(pika implementation: `frameworks/python-pika.md` §5)*

### Persistent Messages

```
# ✅ Correct: persistent delivery mode — survives broker restart
publish(
    exchange="orders.events",
    routing_key="orders.order.created",
    body=json(event_payload),
    properties={
        delivery_mode: persistent,        # AMQP delivery-mode 2 = persistent
        content_type: "application/json",
        content_encoding: "utf-8",
        message_id: uuid4(),              # unique ID for idempotency
        correlation_id: request_id,       # trace parent
        timestamp: now(),
        headers: {
            event_type: "OrderCreated",
            schema_version: "1.0",
            source_service: "orders-service",
        },
    },
)

# ❌ Wrong: non-persistent (transient) message in a durable queue offers no guarantees
properties={delivery_mode: transient}   # AMQP delivery-mode 1 = data lost on restart
```

### Publisher Confirms

Always enable publisher confirms in production to guarantee messages reached the broker:

```
# ✅ Correct: publisher confirms for at-least-once delivery guarantee
channel.enable_publisher_confirms()

try:
    channel.publish(
        exchange="orders.events",
        routing_key="orders.order.created",
        body=payload,
        properties={delivery_mode: persistent},
        mandatory=true,   # broker returns unroutable messages instead of silently dropping
    )
catch UnroutableError:
    log.error("Message returned — no queue bound to routing key")
    raise   # not delivered: keep it in the outbox or let the caller retry
catch NackError:
    log.error("Broker NACKed the message")
    raise   # not delivered: republish later with the same message_id
```

### Message Size

- **Keep messages small** (< 128 KB). For large payloads, store the data externally (S3, database) and publish a reference.
- **Use `content_type`** to declare serialization format explicitly (`application/json`, `application/protobuf`).
- **Include `message_id`** on every message for idempotency and deduplication tracking.
- **Include `correlation_id`** (trace/request ID) on every message for distributed tracing.

---

## 6. Consumer Best Practices

*(pika implementation: `frameworks/python-pika.md` §6)*

### Manual Acknowledgment

**Always use manual ack** in production. Auto-ack drops messages on consumer crash.

```
# ✅ Correct: manual ack — acknowledge only after successful processing
function on_message(message):
    try:
        event = json_parse(message.body)
        process_event(event)              # idempotent business logic
        message.ack()

    catch PermanentError as exc:
        log.error("Permanent failure, dead-lettering", error=exc)
        publish_to_dlq(message)      # explicit, confirmed (§7)
        message.ack()

    catch Exception as exc:          # transient and unknown errors
        log.warning("Processing failed, delayed retry", error=exc)
        message.nack(requeue=false)  # → retry queue (§7); a crash-loop is never the answer

# requeue=true redelivers at once (a hot loop during an outage) and counts toward the quorum
# delivery limit (20 by default on RabbitMQ 4.x); use it only to hand messages back on shutdown.

consume(queue="inventory.reserve", handler=on_message, auto_ack=false)  # ❌ Never auto-ack=true in production

# ❌ Wrong: auto-ack drops messages on consumer crash mid-processing
consume(queue="inventory.reserve", handler=process, auto_ack=true)
```

### Prefetch Count (QoS)

```
# ✅ Correct: set prefetch before consuming
channel.set_qos(prefetch_count=10)   # consumer-level, recommended

# Rules:
# prefetch_count=1  → slow processors / many consumers / strict fairness
# prefetch_count=10-50 → balanced; good starting point
# prefetch_count=100+ → fast processors / few consumers / maximize throughput
# prefetch_count=0 → DANGEROUS: unlimited — can OOM consumer on restart flood
```

**Prefetch tuning guide:**

| Scenario | Recommended `prefetch_count` |
|---|---|
| Slow, variable processing (DB writes, HTTP calls) | 1–5 |
| Balanced workloads | 10–20 |
| Fast processing (in-memory transforms) | 100–500 |
| Single consumer, high throughput | 500–1000 |

**Never** set `prefetch_count=0` (unlimited) — the consumer buffers the whole backlog in memory, and a crash redelivers all of it in one burst. (Unacked messages are redelivered on a crash at any prefetch value.)

**Long work must not block the client's I/O loop:** stalled heartbeats or exceeding `consumer_timeout` (30 minutes by default) close the channel and redeliver the message, so it runs twice. Do long work off the I/O thread and acknowledge through the client's thread-safe hand-off (pika: §6 of `frameworks/python-pika.md`).

### Idempotency

Every consumer **must** be idempotent — the same message may be delivered more than once (at-least-once delivery).

The dedup record **must commit in the same database transaction** as the business change, guarded
by a unique key; a separate store (Redis, cache) is not atomic with it — a failed commit after the
dedup write turns the redelivery into a silent loss. Keep inbox rows longer than the longest DLQ
replay window.

```
# ✅ Correct: inbox row and business change commit together; ack after commit
function process_event(message):
    message_id = message.properties.message_id
    if message_id is empty:
        publish_to_dlq(message); message.ack(); return      # cannot be deduplicated
    with db.transaction():
        first_time = db.execute(
            "INSERT INTO inbox (message_id) VALUES (:id) ON CONFLICT (message_id) DO NOTHING RETURNING 1",
            id=message_id)
        if first_time:
            apply_business_logic(json_parse(message.body))
    message.ack()
```

---

## 7. Dead Letter Exchanges & Retry Pattern

*(pika implementation: `frameworks/python-pika.md` §7)*

### Dead Letter Exchange Setup

A queue's `x-dead-letter-routing-key` replaces the message's routing key, so `nack(requeue=false)`
always routes to that queue's `x-dead-letter-routing-key` — a consumer cannot pick "retry" for one
failure and "dead" for another by nacking (rabbitmq.com/docs/dlx). The give-up path therefore
publishes to the DLQ explicitly. Quorum dead-lettering is at-most-once unless the queue sets
`x-dead-letter-strategy: at-least-once`.

```
# ✅ Correct: main → (nack) → retry queue (TTL) → main … → explicit publish to the DLQ at the limit
function declare_queue_with_dlx(queue_name, exchange_name, routing_key, retry_delay_ms=30_000):
    dlx_exchange = queue_name + ".dlx"
    dlq_name     = queue_name + ".dlq"
    retry_queue  = queue_name + ".retry"
    at_least_once = {x-queue-type: quorum, x-dead-letter-strategy: at-least-once,
                     x-overflow: reject-publish}

    declare_exchange(name=dlx_exchange, type=direct, durable=true)
    declare_queue(name=dlq_name, durable=true, arguments={x-queue-type: quorum})
    bind_queue(queue=dlq_name, exchange=dlx_exchange, routing_key="dead")   # explicit publishes only

    declare_queue(name=retry_queue, durable=true, arguments=at_least_once + {
        x-message-ttl: retry_delay_ms,
        x-dead-letter-exchange: exchange_name,        # back to the main exchange on expiry
        x-dead-letter-routing-key: routing_key,
    })
    bind_queue(queue=retry_queue, exchange=dlx_exchange, routing_key="retry")

    declare_queue(name=queue_name, durable=true, arguments=at_least_once + {
        x-dead-letter-exchange: dlx_exchange,
        x-dead-letter-routing-key: "retry",           # every nack(requeue=false) goes here
        x-delivery-limit: 20,
    })
```

### Bounded Retries with the x-death Header

The broker adds one `x-death` entry per `{queue, reason}` pair, each with a `count`. One retry
cycle adds two (`rejected` at the main queue, `expired` at the retry queue), so count only the main
queue's rejections. A single retry queue gives a fixed delay; for real backoff declare one retry
queue per delay tier and publish to the tier explicitly.

```
# ✅ Correct: bounded retries, then an explicit, confirmed publish to the DLQ
MAX_RETRIES = 4

function on_message(message):
    attempts = rejections_from(message.properties.headers, queue="inventory.reserve")
    if message.properties.headers.get("x-delivery-count", 0) >= 15:   # quorum redelivery counter
        publish_to_dlq(message); message.ack(); return   # crash-looping message: never nacked
    try:
        process_message(json_parse(message.body))
        message.ack()
    catch Exception as exc:
        if attempts >= MAX_RETRIES:
            log.error("Retries exhausted, dead-lettering", attempts=attempts)
            publish(exchange="inventory.reserve.dlx", routing_key="dead", body=message.body,
                    properties=message.properties, mandatory=true)   # confirms on: raises if not stored
            # (publishing on the consumer's channel is a deliberate exception to "separate
            #  connections": DLQ traffic is rare, and the ack must wait for the DLQ's confirm)
            message.ack()
            return
        message.nack(requeue=false)                                   # → retry queue

function rejections_from(headers, queue):
    for record in headers.get("x-death", []):
        if record.queue == queue and record.reason == "rejected":
            return record.count
    return 0
```

### DLQ Monitoring & Reprocessing

```
# ✅ Correct: alert on DLQ growth, provide reprocess tooling
# Monitor DLQ depth: if >0 for >5 minutes → PagerDuty alert

# Manual reprocess: use a dynamic shovel to move DLQ messages back to the
# main exchange (requires the rabbitmq_shovel plugin)
rabbitmqctl set_parameter shovel reprocess-inventory-dlq \
  '{"src-uri": "amqp://", "src-queue": "inventory.reserve.dlq",
    "dest-uri": "amqp://", "dest-exchange": "inventory.events",
    "dest-exchange-key": "inventory.reserve.retry",
    "src-delete-after": "queue-length"}'
# Alternatively: a dedicated reprocessor consumer that reads the DLQ,
# inspects x-death headers, and republishes with backoff.
```

---

## 8. Security

Full detail (vhost layout, least-privilege RBAC, deleting `guest`, TLS/mTLS configuration,
secrets management) lives in `references/operations.md` — load it before configuring
broker security or reviewing a production topology. Orientation: one vhost per
environment × application; per-service users with regex-scoped configure/write/read
permissions; delete the default `guest` user; TLS-only (5671) with mTLS for
service-to-service connections; credentials from a secrets manager, never hardcoded.

---

## 9. High Availability & Clustering

Full detail (cluster topology, quorum-queue arguments, load balancing) lives in
`references/operations.md` — load it before designing an HA deployment. Orientation:
minimum 3 nodes with `cluster_partition_handling = pause_minority`; quorum queues
(`x-queue-type: quorum`) for HA — classic mirrored queues are deprecated and removed in
4.x; front the cluster with a load balancer and spread connections across nodes.

---

## 10. Architectural Patterns

### Competing Consumers (Work Queue)

Scale processing horizontally by connecting multiple consumers to the same queue. RabbitMQ distributes messages round-robin.

```
Publisher → Direct Exchange → work.queue → Consumer 1
                                        → Consumer 2
                                        → Consumer 3
```

**Rules:** Set `prefetch_count` to control fair dispatch. Use quorum queues for HA. Each consumer must be idempotent.

### Pub/Sub with Topic Exchange

```
Publisher → Topic Exchange (orders.events)
               ├─ routing: orders.# → audit.orders queue → Audit Service
               ├─ routing: orders.order.created → inventory.reserve queue → Inventory Service
               └─ routing: orders.order.created → email.notifications queue → Email Service
```

### Outbox Pattern (at-least-once delivery)

Prevent losing events when the database commits but the publish fails. The outbox makes the state
change and the event atomic; the relay delivers each row **at least once**, so consumers deduplicate
on `message_id` (§6). This file owns the outbox schema; `code-standards/software-architecture/references/design-patterns.md`
points here.

*(pika implementation: `frameworks/python-pika.md` §10)*

```
# ✅ Correct: state change and outbox row in one transaction
with db.transaction():
    order = create_order(payload)
    db.execute("INSERT INTO outbox (id, aggregate_id, event_type, payload) VALUES (:id, :agg, :evt, :p)",
               id=uuid4(), agg=order.id, evt="OrderCreated", p=json(order))
# outbox columns: id (PK, used as message_id), aggregate_id, event_type, payload, status
# (PENDING | PUBLISHED | FAILED), claimed_by, claimed_at, attempts, last_error, created_at;
# partial index on created_at WHERE status = 'PENDING'; batched retention of PUBLISHED rows.

# ✅ Correct: relay — claim in a short transaction, publish with confirms, then mark
channel.confirm_delivery()
function relay_once(worker_id):
    with db.transaction():          # claim and commit before any network I/O
        rows = db.query("UPDATE outbox SET claimed_by = :me, claimed_at = now(), attempts = attempts + 1 "
                        "WHERE id IN (SELECT id FROM outbox WHERE status = 'PENDING' "
                        "  AND (claimed_at IS NULL OR claimed_at < now() - interval '5 minutes') "
                        "  ORDER BY created_at LIMIT 100 FOR UPDATE SKIP LOCKED) "
                        "RETURNING id, event_type, payload, attempts", me=worker_id)
    for row in rows:
        try:
            publish(exchange="orders.events", routing_key="orders." + lower(row.event_type),
                    body=bytes(json(row.payload)), mandatory=true,
                    properties={delivery_mode: persistent, message_id: row.id})   # returns after confirm
        catch (NackError, UnroutableError) as exc:
            result = db.execute("UPDATE outbox SET last_error = :e WHERE id = :id AND claimed_by = :me "
                       "AND attempts = :claim_attempt AND status = 'PENDING'",
                       e=exc, id=row.id, me=worker_id, claim_attempt=row.attempts)
            if result.rowcount == 0: log.warning("outbox claim lost", id=row.id)
            continue                # stays PENDING; reclaimed after the stale window
        with db.transaction():
            result = db.execute("UPDATE outbox SET status = 'PUBLISHED' WHERE id = :id AND claimed_by = :me "
                       "AND attempts = :claim_attempt AND status = 'PENDING'",
                       id=row.id, me=worker_id, claim_attempt=row.attempts)
            if result.rowcount == 0: log.warning("outbox claim lost", id=row.id)
```

The incremented `attempts` value is the claim generation: fence both outcomes with it, the
worker ID, and pending status. A zero-row update means the claim was lost or the row is already
terminal; record that outcome rather than overwriting it. Fencing database updates cannot prevent
a stale worker publishing, so consumers still need idempotency. Do not reset `attempts` while old
workers might run. Alert on repeatedly expired claims: a crash before the failure handler does
not itself transition a row to FAILED.

### Saga Pattern (Distributed Transactions)

Orchestrate multi-service workflows via compensating transactions:

```
OrderService  →  orders.events (order.created)
                 ↓
InventoryService (reserve stock)
  → success: inventory.events (stock.reserved) → PaymentService
  → failure: inventory.events (stock.failed)   → OrderService (compensate: cancel order)
```

**Rules:** Every saga step must be idempotent and define a compensating action. Include a `correlation_id` on all messages to correlate saga steps.

### CQRS + Event Sourcing

```
Command → Command Handler → DB (write model) + publishes domain events
Domain events → Topic Exchange → read model projectors (Update query-side DB)
                               → other bounded context consumers
```

---

## 11. Observability & Monitoring

Full detail (core plugins, Prometheus scrape config, the alert-threshold table, management
API queries, OpenTelemetry trace propagation, logging standards) lives in
`references/operations.md` — load it before wiring monitoring or tracing. Orientation:
enable `rabbitmq_prometheus` + `rabbitmq_management` on every deployment; alert on queue
depth, zero consumers, DLQ depth > 0, memory watermark, and free disk; propagate trace
context through message headers; structured-log every message lifecycle event.

---

## 12. Configuration & Tuning

The deep tuning sub-block of the `rabbitmq.conf` production template — networking/listener
setup, memory and disk watermarks, credit-based flow control, and heartbeat — lives in
`references/operations.md`; load it before tuning a production broker. Orientation:
TLS-only listeners, flow control triggered at 60% RAM, 2× free-disk headroom,
`heartbeat = 60`. Day-to-day configuration (limits, management, logging) stays below.

### `rabbitmq.conf` Production Template

```ini
## Queue / Message limits
max_message_size = 134217728    # 128 MB hard limit

## Management
management.load_definitions = /etc/rabbitmq/definitions.json   # load topology on boot

## Logging
log.file.level = warning
log.console = true
log.console.level = info
log.console.formatter = json
```

### Topology-as-Code (Definitions)

Declare all exchanges, queues, bindings, users, and vhosts in a versioned `definitions.json`. Load it at broker startup to ensure consistent, reproducible topology:

```json
{
  "vhosts": [{ "name": "/production/orders" }],
  "users": [{
    "name": "orders_service",
    "password_hash": "<bcrypt-hash>",
    "tags": ""
  }],
  "permissions": [{
    "user": "orders_service",
    "vhost": "/production/orders",
    "configure": "^(orders|inventory)\\.",
    "write": "^orders\\.events$",
    "read": "^inventory\\..*$"
  }],
  "exchanges": [{
    "name": "orders.events",
    "vhost": "/production/orders",
    "type": "topic",
    "durable": true,
    "auto_delete": false
  }],
  "queues": [{
    "name": "inventory.reserve",
    "vhost": "/production/orders",
    "durable": true,
    "arguments": {
      "x-queue-type": "quorum",
      "x-dead-letter-exchange": "inventory.reserve.dlx",
      "x-dead-letter-routing-key": "retry",
      "x-dead-letter-strategy": "at-least-once",
      "x-overflow": "reject-publish",
      "x-max-length": 100000,
      "x-delivery-limit": 20
    }
  }],
  "bindings": [{
    "source": "orders.events",
    "vhost": "/production/orders",
    "destination": "inventory.reserve",
    "destination_type": "queue",
    "routing_key": "orders.order.created"
  }]
}
```

---

## Anti-pattern quick reference

| Anti-pattern | Instead |
|---|---|
| Using the default exchange in production | Always declare and use named exchanges |
| camelCase or spaces in exchange/queue names | All lowercase with dots or underscores, domain-prefixed |
| Fanout exchange when selective filtering is needed | Use a topic exchange |
| Classic non-durable queue in production | Durable quorum queue (`x-queue-type: quorum`) |
| Classic mirrored queues (`x-ha-policy`) | Quorum queues — mirrored queues are deprecated, removed in 4.x |
| Queue declared without a dead-letter exchange | Set `x-dead-letter-exchange` on every workqueue |
| Unbounded queue growth | Length limit with `x-overflow: reject-publish`; TTL only for data that expires (`drop-head`/TTL discard work silently) |
| New connection per message publish | Reuse long-lived connections — one for publishing, one for consuming |
| Sharing a connection or channel across threads | Follow the client's threading model (pika 1.x: one connection per thread; `add_callback_threadsafe` to hand off) |
| Transient messages (delivery-mode 1) in a durable queue | Persistent delivery mode (2) on every production message |
| Publishing without confirms | Enable publisher confirms and `mandatory=true` |
| Auto-ack on consumers | Manual ack only after successful processing |
| `nack(requeue=true)` as the retry mechanism | Delayed retry queue; explicit DLQ publish at the limit; `x-delivery-limit` backstop |
| Dedup record in Redis beside a DB transaction | Inbox row with `ON CONFLICT (message_id) DO NOTHING` in the same transaction |
| Outbox row marked published without a broker confirm | `confirm_delivery()`; mark after the publish returns |
| `prefetch_count=0` (unlimited) | Set an explicit prefetch per consumer channel |
| Default `guest` user or `.*` permissions in production | Delete `guest`; per-service users with least-privilege regexes |
| Plaintext AMQP (5672) or hardcoded credentials in production | TLS-only (5671); credentials from environment / secrets manager |

---

## Pre-flight checklist — run before delivering any RabbitMQ topology or messaging code

Every PR or deployment touching RabbitMQ configuration must pass:

- [ ] All exchanges and queues declared as `durable=true`.
- [ ] All queues use `x-queue-type: quorum` (not classic mirrored).
- [ ] Every queue has `x-dead-letter-exchange` configured.
- [ ] Quorum queues that dead-letter set `x-dead-letter-strategy: at-least-once` and `x-overflow: reject-publish`; no TTL on work queues unless the data expires.
- [ ] The give-up path publishes to the DLQ explicitly; attempts count only the main queue's `rejected` x-death entry.
- [ ] Auto-ack disabled on all consumers; manual ack used.
- [ ] `prefetch_count` set per consumer channel (not 0).
- [ ] All consumers are idempotent via an inbox row in the business transaction (tested with duplicate delivery).
- [ ] Consumers catch unknown exceptions (nack to retry) and reconnect after broker loss.
- [ ] Publisher confirms enabled on all production publishers.
- [ ] All messages use persistent delivery mode.
- [ ] `guest` user deleted or restricted to localhost.
- [ ] Per-service users with least-privilege permissions.
- [ ] TLS enabled; plaintext listener disabled.
- [ ] `rabbitmq_prometheus` plugin enabled; metrics scraped.
- [ ] DLQ alerting configured (alert when depth > 0).
- [ ] Topology declared as code (`definitions.json`) in version control.
- [ ] Retry topology tested end-to-end in staging.
