---
name: zeno-redis-patterns
description: >
  Redis patterns for caching, distributed locks, pub/sub, and connection management —
  and the canonical, single-source-of-truth implementation for production rate limiting
  (fixed-window and sliding-window, Redis-backed). Use whenever adding a cache layer,
  building distributed coordination, throttling an API, or reviewing whether a rate
  limiter is safe for a multi-replica deployment. Any skill needing rate-limiting
  guidance should point here rather than reimplementing it. Trigger on: "add caching",
  "cache this endpoint", "rate limit this API", "throttle requests", "distributed lock",
  "Redis pattern", "session storage", "pub/sub", "Redis streams", "cache invalidation",
  "connection pooling for Redis", "Redis cluster", "prevent thundering herd".
---

# Redis Patterns

Redis is an in-memory data structure store — strings, hashes, lists, sets, sorted sets,
streams. Individual commands are atomic on a single instance; multi-step workflows need
Lua scripts, `MULTI`/`EXEC`, or a pipeline to stay atomic. Clients talk RESP over TCP;
always use a connection pool, never a fresh connection per request.

## When to reach for this skill

- Adding a cache layer in front of a database or slow computation
- Throttling or rate-limiting a public or internal API
- Coordinating work across processes or replicas (locks, leader election)
- Storing sessions, short-lived tokens, or leaderboards
- Fanning out events via Pub/Sub or Streams
- Configuring Redis for production: pooling, eviction, clustering, HA

## Data structure cheat sheet

| Use case | Structure | Example key |
|---|---|---|
| Simple cache | String | `product:123` |
| User session | Hash | `session:abc` |
| Leaderboard | Sorted Set | `scores:weekly` |
| Unique visitors | Set | `visitors:2024-01-01` |
| Activity feed | List | `feed:user:456` |
| Event stream | Stream | `events:orders` |
| Counters / rate limits | String (`INCR`) or Sorted Set | `ratelimit:user:123` |
| Approximate unique count | HyperLogLog | `hll:pageviews` |

## Caching patterns

**Cache-aside (lazy loading)** — read path checks cache first, falls through to the
source of truth on miss, then populates the cache:

```python
def get_product(product_id: int):
    cache_key = f"product:{product_id}"
    cached = r.get(cache_key)
    if cached:
        return json.loads(cached)
    product = db.query("SELECT * FROM products WHERE id = %s", product_id)
    r.setex(cache_key, 3600, json.dumps(product))  # TTL: 1 hour
    return product
```

**Write-through** — update the source of truth, then immediately overwrite the cache
entry in the same request, for stronger consistency than cache-aside:

```python
def update_product(product_id: int, data: dict):
    db.execute("UPDATE products SET ... WHERE id = %s", product_id)
    r.setex(f"product:{product_id}", 3600, json.dumps(data))
```

**Tag-based invalidation** — group related keys under a set so a category change can
invalidate every cached entry that depends on it:

```python
def cache_product(product_id: int, category_id: int, data: dict):
    key, tag = f"product:{product_id}", f"tag:category:{category_id}"
    pipe = r.pipeline(transaction=True)
    pipe.setex(key, 3600, json.dumps(data))
    pipe.sadd(tag, key)
    pipe.expire(tag, 3600)
    pipe.execute()

def invalidate_category(category_id: int):
    tag = f"tag:category:{category_id}"
    keys = r.smembers(tag)
    if keys:
        r.delete(*keys)
    r.delete(tag)
```

**Cache miss stampede prevention** — take a lock around the fetch so a cold cache
under concurrent load triggers one recomputation, not N:

```python
def get_with_lock(key: str, fetch_fn, ttl: int = 300):
    cached = r.get(key)
    if cached:
        return json.loads(cached)
    with local_lock_for(key):          # in-process only — see note below
        cached = r.get(key)            # re-check after acquiring
        if cached:
            return json.loads(cached)
        value = fetch_fn()
        r.setex(key, ttl, json.dumps(value))
        return value
```

> An in-process lock only protects a single process. For multi-process or multi-replica
> deployments, replace it with the distributed lock below — the same constraint that
> makes in-process rate limiting wrong (next section) applies here too.

## Rate Limiting

**This section is the canonical implementation for production rate limiting in this
repo.** Any skill that needs to throttle an API — including `zeno-security-review` —
should link here (`zeno-redis-patterns#rate-limiting`) instead of reimplementing its own
limiter.

**Do not use an in-process limiter (e.g. `express-rate-limit` with its default memory
store) for a production API.** It fails in three specific ways:

| Failure mode | Why it happens |
|---|---|
| Resets on every deploy | Counters live in process memory; a restart zeroes them |
| Doesn't work across replicas | Each replica has its own counter, so N replicas silently multiply the effective limit by N |
| Fails open under memory pressure | No shared state to fall back to, so a crashed/restarted process temporarily allows unlimited traffic |

A rate limiter must live in a store shared by every replica and outlive process
restarts — that means Redis (or an equivalent shared store), never local memory.

**Fixed window** — simple, cheap, allows brief bursts at window boundaries:

```python
def is_rate_limited(user_id: int, limit: int = 100, window: int = 60) -> bool:
    key = f"ratelimit:{user_id}:{int(time.time()) // window}"
    pipe = r.pipeline(transaction=True)
    pipe.incr(key)
    pipe.expire(key, window)
    count, _ = pipe.execute()
    return count > limit
```

**Sliding window (Lua, atomic)** — accurate per-user throttling with no boundary burst:

```lua
-- sliding_window.lua
-- BOTH keys are declared in KEYS. A script must never construct a key name it did not
-- receive: under Redis Cluster an undeclared key can hash to a different slot than the
-- declared one and the call is rejected (CROSSSLOT), so the script works on a single node
-- and fails in the topology you actually deploy. Pass the two keys in the same hash tag —
-- e.g. rl:{user:42} and rl:{user:42}:seq — so they are guaranteed co-located.
local key = KEYS[1]
local seq_key = KEYS[2]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local ttl = math.ceil(window / 1000)

redis.call('ZREMRANGEBYSCORE', key, 0, now - window)
local count = redis.call('ZCARD', key)

if count < limit then
    local seq = redis.call('INCR', seq_key)
    redis.call('EXPIRE', seq_key, ttl)
    redis.call('ZADD', key, now, now .. '-' .. seq)
    redis.call('EXPIRE', key, ttl)
    return 1
end
return 0
```

Invoke with both keys, hash-tagged so Cluster co-locates them:

```python
# numkeys=2, then the two keys, then the args
allowed = client.eval(
    SLIDING_WINDOW_LUA, 2,
    f"rl:{{{user_id}}}", f"rl:{{{user_id}}}:seq",
    int(time.time() * 1000), window_ms, limit,
)
```

```python
sliding_window = r.register_script(open('sliding_window.lua').read())

def allow_request(user_id: int) -> bool:
    key = f"ratelimit:sliding:{user_id}"
    now = int(time.time() * 1000)
    return bool(sliding_window(keys=[key], args=[now, 60000, 100]))
```

Use fixed-window for low-traffic endpoints where occasional boundary bursts are
tolerable; use sliding-window when you need an accurate per-user cap.

## Distributed locks

**Single-node lock (`SET NX PX` + token-checked release):**

```python
def acquire_lock(resource: str, ttl_ms: int = 5000) -> str | None:
    token = str(uuid.uuid4())
    acquired = r.set(f"lock:{resource}", token, px=ttl_ms, nx=True)
    return token if acquired else None

def release_lock(resource: str, token: str) -> bool:
    release_script = """
    if redis.call('get', KEYS[1]) == ARGV[1] then
        return redis.call('del', KEYS[1])
    else
        return 0
    end
    """
    return bool(r.eval(release_script, 1, f"lock:{resource}", token))

token = acquire_lock("order:payment:123")
if token:
    try:
        process_payment()
    finally:
        release_lock("order:payment:123", token)
```

The release script checks the token before deleting — without it, a process could
release a lock it no longer holds (e.g. after its own TTL expired and someone else
acquired it). For multi-node Redis deployments, use `redlock-py`, which implements the
full Redlock algorithm rather than a single-instance approximation.

## Pub/Sub and Streams

**Pub/Sub** — fire-and-forget broadcast, no delivery guarantee, no replay:

```python
def publish_event(channel: str, payload: dict):
    r.publish(channel, json.dumps(payload))

def subscribe_events(channel: str):
    pubsub = r.pubsub()
    pubsub.subscribe(channel)
    for message in pubsub.listen():
        if message['type'] == 'message':
            handle(json.loads(message['data']))
```

**Streams** — consumer groups, replayable. At-least-once only if the consumer also recovers its
pending entries: an entry delivered to a consumer that crashes stays in the group's pending list
(PEL) until someone reads it by ID or claims it. Durability depends on persistence: use AOF
(`appendfsync everysec` or `always`) and remember that replication is asynchronous — an entry
acknowledged by the primary can be missing after a failover (`WAIT` narrows the window).

```python
import redis

MAX_DELIVERIES = 5

def emit(stream: str, event: dict):
    # MAXLEN trims by count whether or not groups have processed the entries: size it above the
    # largest backlog you tolerate (on Redis >= 8.2, trimming with ACKED keeps unprocessed entries).
    r.xadd(stream, event, maxlen=1_000_000, approximate=True)

try:
    r.xgroup_create('events:orders', 'processor', id='0', mkstream=True)
except redis.ResponseError as exc:
    if 'BUSYGROUP' not in str(exc):   # only "group already exists" is expected
        raise

def handle(stream, group, consumer, entries):
    for msg_id, data in entries:
        try:
            process(data)                     # idempotent: entries can be delivered again
            r.xack(stream, group, msg_id)
        except Exception:
            logger.exception('stream entry failed', extra={'stream_id': msg_id})   # left pending

def dead_letter_poison(stream, group):
    for p in r.xpending_range(stream, group, min='-', max='+', count=100, idle=60_000):
        # idle: skip entries a live consumer is still working on
        if p['times_delivered'] >= MAX_DELIVERIES:
            entry = r.xrange(stream, min=p['message_id'], max=p['message_id'])
            if entry:   # empty when MAXLEN already trimmed it: just ack
                r.xadd(f'{stream}:dlq', {**entry[0][1], 'source_id': p['message_id']})
            r.xack(stream, group, p['message_id'])

def consume(stream: str, group: str, consumer: str, stop):
    cursor = '0-0'
    # 1. On start, re-read this consumer's own pending entries (ID '0' = my PEL, not new entries)
    last_id = '0'   # must advance: a failed entry stays pending, so re-reading '0' never ends
    while True:
        reply = r.xreadgroup(group, consumer, {stream: last_id}, count=100) or []
        entries = [e for _, es in reply for e in es]
        if not entries:
            break
        handle(stream, group, consumer, entries)   # failures stay pending for XAUTOCLAIM below
        last_id = entries[-1][0]
    while not stop.is_set():
        # 2. Take over entries idle too long on crashed consumers (3-element reply: Redis >= 7)
        cursor, claimed, _ = r.xautoclaim(stream, group, consumer, min_idle_time=60_000,
                                          start_id=cursor, count=10)
        handle(stream, group, consumer, claimed)
        dead_letter_poison(stream, group)
        # 3. New entries
        for _, entries in r.xreadgroup(group, consumer, {stream: '>'}, count=10, block=2000) or []:
            handle(stream, group, consumer, entries)
```

Prefer Streams over Pub/Sub whenever you need delivery guarantees, consumer groups, or
replay for late-joining consumers.

## Key design and TTL

```
resource:id:field        user:123:profile
namespace:resource:id    myapp:ratelimit:user:123
resource:date            stats:pageviews:2024-01-01
```

| Data type | Suggested TTL |
|---|---|
| User session | 24h |
| API response cache | 5–15 min |
| Rate limit window | Match window size |
| Short-lived token | 5–10 min |
| Leaderboard | 1h–24h |
| Static/reference data | 1h–1 week |

Every key gets a TTL, except stream and queue keys — a TTL there deletes every unprocessed
entry at once; bound those with `MAXLEN`/`MINID` instead. A cache key without a TTL accumulates
forever and becomes memory pressure nobody notices until eviction starts.

## Connection management

```python
from redis import ConnectionPool, Redis

pool = ConnectionPool(
    host='localhost', port=6379, db=0, max_connections=20,
    decode_responses=True, socket_connect_timeout=2, socket_timeout=2,
)
r = Redis(connection_pool=pool)
```

Cluster mode and Sentinel (HA) use the same client interface with a different entry
point (`RedisCluster`, `Sentinel`) — pick the one that matches your topology, not the
one that's simplest to type.

## Eviction policies

| Policy | Behavior | Best for |
|---|---|---|
| `noeviction` | Errors on write when full | Queues / critical data that must never be silently dropped |
| `allkeys-lru` | Evicts least recently used | General-purpose cache |
| `volatile-lru` | LRU, only among keys with a TTL | Mixed cache + persistent data in one instance |
| `allkeys-lfu` | Evicts least frequently used | Skewed access patterns |
| `volatile-ttl` | Evicts soonest-to-expire first | Prioritize keeping long-lived data |

Set via `redis.conf`: `maxmemory-policy allkeys-lru`.

## Anti-pattern quick reference

| Anti-pattern | Instead |
|---|---|
| In-process rate limiter (`express-rate-limit` memory store) on a multi-replica API | Redis-backed fixed or sliding window (see Rate Limiting above) |
| Cache keys with no TTL | Always set a TTL (streams and queues: bound with `MAXLEN`/`MINID`, never a TTL) |
| Stream consumer that only reads `>` | Drain its own PEL on start, `XAUTOCLAIM` stale entries, dead-letter by delivery count |
| `KEYS *` in production | Use `SCAN` with a cursor |
| Storing large blobs (>100KB) in Redis | Store a reference; fetch the blob from object storage |
| One Redis instance for cache, queue, and locks | Separate DBs or instances so a queue backlog can't evict cache entries |
| Releasing a distributed lock without checking the token | Always verify ownership in the release script before deleting |
| Cold-cache stampede with no lock | Use the lock-around-fetch pattern or probabilistic early expiry |
| `FLUSHALL` run casually | Scope deletes by key pattern; treat `FLUSHALL` as a destructive, deliberate action |

## Pre-flight checklist — run before delivering any Redis-backed pattern

- [ ] Every key that isn't meant to live forever has a TTL
- [ ] Any rate limiter is Redis-backed (or another shared store), never in-process memory
- [ ] Multi-step operations that must be atomic use a pipeline, `MULTI`/`EXEC`, or Lua
- [ ] Distributed locks verify the token on release, not just on acquire
- [ ] Connection access goes through a pool, not a fresh connection per call
- [ ] Cache invalidation path is defined for every cache-aside/write-through key added
- [ ] Streams are used instead of Pub/Sub wherever delivery guarantees or replay matter
- [ ] `maxmemory-policy` is set deliberately, not left at the Redis default
