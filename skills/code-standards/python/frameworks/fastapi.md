# FastAPI Standards

Apply these FastAPI standards whenever generating, reviewing, or refactoring FastAPI code — they
are aligned with the official FastAPI documentation, PEP 8, and community-proven patterns.

General Python style (PEP 8/20/257, naming, type hints, docstrings, exceptions, idioms) is
covered by the parent `../SKILL.md` — read it first. This file only covers what's specific
to FastAPI, including its production/operational side (app factory and lifespan wiring, auth
patterns, transactional service layer, ASGI test transport).

---

## 1. Project Structure

Organize code by **feature/domain**, not by file type. Avoid putting all code in a single `main.py`.

```
project/
├── app/
│   ├── main.py                  # App factory, lifespan, router registration
│   ├── config.py                # Settings via pydantic-settings
│   ├── dependencies.py          # Shared FastAPI dependencies
│   ├── database.py              # Async engine + session factory
│   │
│   ├── features/
│   │   ├── heroes/
│   │   │   ├── router.py        # APIRouter with endpoint definitions
│   │   │   ├── schemas.py       # Pydantic request/response models
│   │   │   ├── models.py        # SQLAlchemy ORM models
│   │   │   ├── service.py       # Business logic (orchestration)
│   │   │   ├── repository.py    # DB query logic (data access layer)
│   │   │   ├── dependencies.py  # Feature-specific FastAPI dependencies
│   │   │   └── exceptions.py    # Feature-specific custom exceptions
│   │   └── users/
│   │       └── ...
│   │
│   └── shared/
│       ├── exceptions.py        # Global exception handlers
│       ├── pagination.py        # Reusable pagination schemas
│       └── security.py          # Auth utilities (hashing, JWT)
│
├── tests/
│   ├── conftest.py
│   ├── features/
│   │   └── heroes/
│   │       ├── test_service.py
│   │       └── test_router.py
│   └── factories.py
│
├── alembic/                     # Database migrations
├── pyproject.toml
└── Dockerfile
```

**Key Principles:**

- **Layered Architecture:** `router → service (→ repository)`. Routers handle HTTP; services handle business logic and own the transaction; repositories, where used, hold DB queries.
- **Service Layer:** Business logic lives in `service.py`. Routers must not contain business logic.
- **Repository when it earns its place:** move queries into `repository.py` when they are reused
  across services, complex enough to name, or need an in-memory fake for unit tests (see
  `../references/ddd-clean-architecture.md`). A service that runs two simple `select()` calls can
  use the session directly — a pass-through repository adds a layer and no value.
- **One transaction owner per request:** the top-level service method a handler calls commits, once,
  at the end. Repositories and nested services `add`/`flush` but never `commit`, so one request is
  one transaction and a failure part-way leaves nothing half-written.

---

## 2. Pydantic Schemas (v2)

FastAPI uses Pydantic v2. All request/response data must be validated through Pydantic schemas.

- **Separate Models per Operation:** Define distinct schemas for Create, Read, and Update operations (e.g., `HeroCreate`, `HeroRead`, `HeroUpdate`). Never reuse schemas that expose different fields.
- **Server-owned fields stay out of write schemas:** `id`, `owner_id`, `tenant_id`, `role`, `is_admin`, timestamps and anything else the server decides never appear in a Create/Update schema, so a client cannot set them (OWASP API3:2023, mass assignment). Set them in the service from the authenticated user.
- **Never Return ORM Models Directly:** Always return a Pydantic `Read` schema from endpoints, never a raw SQLAlchemy model.
- **Use `model_config`:** Configure serialization behavior (e.g., `from_attributes=True` for ORM mode) via `model_config = ConfigDict(from_attributes=True)`.
- **Field Validation:** Use Pydantic's `Field()` to add constraints (`min_length`, `max_length`, `gt`, `ge`, `pattern`, description, examples). (Pydantic v2 renamed the v1 regular-expression argument to `pattern`; the old name now raises an error.)
- **Settings via `pydantic-settings`:** Use `BaseSettings` for all application configuration loaded from environment variables.
- **`model_validate_json()` over `model_validate(json.loads(...))`:** For JSON payloads, the former is faster as it avoids the intermediate dict.

```python
# ✅ Correct: Separate schemas, ORM mode, field constraints
from pydantic import BaseModel, Field, ConfigDict
import uuid

class HeroBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=255, description="The hero's name")
    power_level: int = Field(..., ge=1, le=3, description="Power level from 1 (Low) to 3 (High)")

class HeroCreate(HeroBase):
    team_id: uuid.UUID

class HeroRead(HeroBase):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    team_name: str

class HeroUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=255)
    power_level: int | None = Field(None, ge=1, le=3)
```

---

## 3. Async Programming (`async`/`await`)

FastAPI is built on ASGI. Correct use of `async`/`await` is critical for performance.

- **`async def` for I/O-bound endpoints:** All path operations hitting a database, external API, or file system must be `async def`.
- **`def` for blocking I/O you cannot make async:** A plain `def` endpoint runs in FastAPI's thread pool, which suits a synchronous driver or client. It does not help CPU-bound work: that still holds the GIL and ties up pool threads — send heavy computation to a process pool or a job queue.
- **Never block the event loop:** Never call blocking code (e.g., `requests.get()`, `time.sleep()`, synchronous file I/O) inside an `async def`. Use `httpx.AsyncClient`, `asyncio.sleep()`, and `aiofiles` instead.
- **Run blocking code off the event loop:** If you must call a blocking library from async code, use `await asyncio.to_thread(fn, ...)` or Starlette's `await run_in_threadpool(fn, ...)`.
- **Concurrent calls:** use `asyncio.TaskGroup` with an `asyncio.Semaphore` limit and an `asyncio.timeout` per external call, not a bare `gather` (`references/workers.md` §3). Open one `AsyncSession` per concurrent task; the request's session is not safe to share between tasks.

```python
# ✅ Correct: Fully async endpoint
@router.get("/{hero_id}", response_model=HeroRead)
async def get_hero(
    hero_id: uuid.UUID,
    service: HeroService = Depends(get_hero_service),
) -> HeroRead:
    return await service.get_hero(hero_id=hero_id)

# ❌ Wrong: Blocking call inside async context
@router.get("/{hero_id}")
async def get_hero(hero_id: int):
    response = requests.get(f"https://external.api/{hero_id}")  # BLOCKS the event loop!
    return response.json()
```

---

## 4. Database with Async SQLAlchemy

- **`create_async_engine`:** Always use the async engine with an async-compatible driver (`asyncpg` for PostgreSQL; `aiosqlite` only for an app that really runs on SQLite, such as a local demo — never as a test stand-in for PostgreSQL).
- **`AsyncSession` via Dependency:** Yield an `AsyncSession` per-request using a FastAPI dependency. Never share sessions across requests.
- **`expire_on_commit=False`:** Set this when creating `async_sessionmaker` to avoid lazy-load errors after commit in async contexts.
- **`await` all DB calls:** Every ORM call (`session.execute()`, `session.commit()`, `session.get()`) must be awaited.
- **Use `select()` from `sqlalchemy`:** Use SQLAlchemy 2.0 style `select(Model).where(...)` statements, not the legacy `.query()` API.
- **Connection Pooling:** Configure `pool_size` and `max_overflow` on the engine for production.
- **Migrations with Alembic:** Use Alembic for all schema migrations. Never use `Base.metadata.create_all()` in production.

```python
# app/database.py
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from app.config import settings

engine = create_async_engine(
    settings.DATABASE_URL,
    pool_size=10,
    max_overflow=20,
    echo=False,
)
AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    expire_on_commit=False,
    class_=AsyncSession,
)

# app/dependencies.py
async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        yield session
```

---

## 5. Dependency Injection

FastAPI's `Depends()` system is the backbone of clean, testable, reusable service composition.

- **Use `Depends()` for:** DB sessions, current user, permission checks, pagination params, rate limiters.
- **Keep Dependencies Focused:** Each dependency should do one thing. Avoid putting business logic in dependencies.
- **Chain Dependencies:** Dependencies can themselves declare dependencies — use this for composing layered auth/authz checks.
- **Use `Annotated` Pattern (FastAPI ≥ 0.95):** Prefer `Annotated[Type, Depends(fn)]` for cleaner function signatures.

```python
# ✅ Correct: Clean layered dependencies with Annotated
from typing import Annotated
from fastapi import Depends
from app.dependencies import get_db
from app.features.users.service import get_current_user
from app.features.heroes.service import HeroService

DB = Annotated[AsyncSession, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]

def get_hero_service(db: DB) -> HeroService:
    return HeroService(db=db)

HeroServiceDep = Annotated[HeroService, Depends(get_hero_service)]

@router.get("/{hero_id}", response_model=HeroRead)
async def get_hero(
    hero_id: uuid.UUID,
    current_user: CurrentUser,
    service: HeroServiceDep,
) -> HeroRead:
    return await service.get_hero(hero_id=hero_id, user=current_user)
```

---

## 6. Routing & API Design

- **Use `APIRouter`:** Define routes in feature-specific `router.py` files. Register them in `main.py` with a prefix and tags.
- **API Versioning:** Prefix all routers with `/api/v1/` (or use sub-applications for major version splits).
- **`response_model`:** Always declare `response_model` on every endpoint for automatic serialization and OpenAPI spec accuracy.
- **`status_code`:** Explicitly declare the correct success `status_code` (e.g., `201` for creates, `204` for deletes).
- **Use `response_model_exclude_unset` / `response_model_exclude_none`:** Trim empty/null fields from responses when appropriate.

```python
# app/features/heroes/router.py
router = APIRouter(prefix="/heroes", tags=["Heroes"])

@router.post("/", response_model=HeroRead, status_code=201)
async def create_hero(payload: HeroCreate, service: HeroServiceDep) -> HeroRead:
    return await service.create_hero(data=payload)

@router.delete("/{hero_id}", status_code=204)
async def delete_hero(hero_id: uuid.UUID, service: HeroServiceDep) -> None:
    await service.delete_hero(hero_id=hero_id)

# app/main.py
from app.features.heroes.router import router as heroes_router
app.include_router(heroes_router, prefix="/api/v1")
```

---

## 7. Authentication & Authorization

- **JWT with OAuth2 Password Bearer:** Use `PyJWT` for JWT encoding/decoding and FastAPI's `OAuth2PasswordBearer` for the security scheme. Do **not** use `python-jose` — it is effectively unmaintained and carries unpatched advisories (CVE-2024-33663/33664); `PyJWT` is the library the official FastAPI security tutorial now uses. `joserfc` is the alternative when you need full JOSE/JWE, not just JWT.
- **Password Hashing:** Use `pwdlib` (Argon2 by default, with a bcrypt fallback) or hash directly with `argon2-cffi`/`bcrypt`. Do **not** use `passlib` — it is unmaintained and `passlib[bcrypt]` 1.7.4 breaks against `bcrypt` ≥ 4.1. Never store plain-text passwords.
- **Short-lived Access Tokens:** Issue access tokens with short expiry (15 min) and rotate refresh tokens.
- **Get Current User via Dependency:** Implement a `get_current_user` dependency that validates the JWT and returns the user, raising `HTTPException(401, headers={"WWW-Authenticate": "Bearer"})` on failure.
- **Authentication and Authorization as Separate Dependencies:** Keep `get_current_user` ("who is this" — 401 on failure) separate from `get_current_active_user` / permission checks ("are they allowed" — 403 on failure). Collapsing them into one dependency loses the ability to return 401 vs 403 correctly; see `zeno-stack/zeno-error-handling` and `zeno-stack/zeno-api-design` for that distinction at the HTTP layer.
- **RBAC via Dependencies:** Implement role checks as dependencies (e.g., `require_admin = Depends(get_current_admin_user)`).
- **Route-level Protection:** Apply auth dependencies at router or endpoint level, never rely on obscurity.
- **Object-level authorization (OWASP API1:2023, BOLA):** authentication and a role check do not
  decide whether *this* caller may touch *this* object. Every handler that takes a resource id loads
  it through a query scoped to the caller — `WHERE id = :id AND owner_id = :user` (or the tenant) —
  in the service or repository, never "load by id, then maybe check". Another user's object gets
  **404**, not 403, so ids cannot be probed. Each resource gets a negative test: a second
  user's token must get 404. See `zeno-stack/zeno-security-review` (IDOR/BOLA/BFLA) for the wider pass.

```python
# app/shared/security.py
import jwt  # PyJWT
from pwdlib import PasswordHash
from app.config import settings

pwd_hash = PasswordHash.recommended()  # Argon2, bcrypt fallback for legacy hashes

def hash_password(password: str) -> str:
    return pwd_hash.hash(password)

def verify_password(plain: str, hashed: str) -> bool:
    return pwd_hash.verify(plain, hashed)

def create_access_token(data: dict) -> str:
    return jwt.encode(
        {**data, "exp": datetime.now(timezone.utc) + timedelta(minutes=15)},
        settings.SECRET_KEY,
        algorithm="HS256",
    )

# Decoding: jwt.decode(token, settings.SECRET_KEY, algorithms=["HS256"])
# raises jwt.ExpiredSignatureError / jwt.InvalidTokenError (both subclass jwt.PyJWTError)


# Authorization layered on top of authentication — separate dependency, 403 not 401
async def get_current_active_user(
    current_user: Annotated[User, Depends(get_current_user)],
) -> User:
    if not current_user.is_active:
        raise HTTPException(status_code=403, detail="Inactive user")
    return current_user


# Object-level authorization: the lookup itself is scoped to the caller
async def get_hero_for(db: AsyncSession, hero_id: uuid.UUID, user: User) -> Hero:
    hero = await db.scalar(
        select(Hero).where(Hero.id == hero_id, Hero.owner_id == user.id)
    )
    if hero is None:  # missing OR someone else's — same answer, no id probing
        raise HeroNotFoundError(hero_id)
    return hero


# tests: the negative case every resource needs
@pytest.mark.asyncio
async def test_other_users_hero_is_not_found(client, hero_of_user_a, headers_user_b):
    response = await client.get(f"/api/v1/heroes/{hero_of_user_a.id}", headers=headers_user_b)
    assert response.status_code == 404
```

---

## 8. Security Best Practices

- **No Secrets in Code:** Load all secrets (DB URL, secret keys, API keys) from environment variables using `pydantic-settings`. Never commit `.env` files with secrets.
- **HTTPS Everywhere:** Deploy behind a reverse proxy (Nginx, Traefik) that terminates TLS. Set `SECURE_*` headers.
- **CORS:** Use `CORSMiddleware` with an explicit `allow_origins` list. Never use `allow_origins=["*"]` in production.
- **Rate Limiting:** Use `fastapi-limiter` (backed by Redis) to throttle sensitive endpoints (login, register, password reset).
- **Input Validation for XSS/Injection:** Pydantic provides the first line of defense. Use `Field(pattern=...)` and strict types to reject unexpected input.
- **SQL Injection Prevention:** Always use SQLAlchemy's parameterized queries. Never concatenate user input into SQL strings.
- **`DEBUG` off in production:** Never expose `debug=True` or detailed tracebacks to clients in production.
- **Avoid Verbose Error Messages:** Catch exceptions globally and return safe, sanitized error responses. Never leak stack traces.
- **Audit Logging:** Log auth events (login, logout, failed auth, permission denied) with contextual information (user, IP, timestamp).
- **Dependency Vulnerability Scanning:** Run `pip-audit` or `safety` in CI to detect known CVEs.

```python
# app/main.py — Secure CORS setup
from fastapi.middleware.cors import CORSMiddleware

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS,  # ["https://app.example.com"]
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)
```

---

## 9. Error Handling

- **Use `HTTPException`** for standard HTTP errors (`404`, `403`, `422`, etc.).
- **Custom Exception Classes:** Define domain-specific exceptions (e.g., `HeroNotFoundException`) and register a global `@app.exception_handler` to convert them to consistent `HTTPException` responses.
- **Consistent Error Schema:** Define a shared Pydantic `ErrorResponse` schema for all error payloads.
- **Validation Error Handling:** FastAPI's 422 responses are automatic via Pydantic. Customize the shape via `RequestValidationError` handler if needed.
- **Never expose internals:** Catch `Exception` globally and return `500` without stack trace details in production.

```python
# app/shared/exceptions.py
from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

class HeroNotFoundException(Exception):
    def __init__(self, hero_id: uuid.UUID):
        self.hero_id = hero_id

class ErrorResponse(BaseModel):
    code: str
    detail: str


async def hero_not_found_handler(request: Request, exc: HeroNotFoundException) -> JSONResponse:
    body = ErrorResponse(code="hero_not_found", detail=f"Hero {exc.hero_id} not found.")
    return JSONResponse(status_code=404, content=body.model_dump())

# app/main.py
app.add_exception_handler(HeroNotFoundException, hero_not_found_handler)
```

---

## 10. Performance Optimization

#### Async & Concurrency

- Ensure all I/O is non-blocking (see Section 3).
- Run independent async calls concurrently with a bounded, time-boxed `TaskGroup` (Section 3).
- Use `BackgroundTasks` only for best-effort work after the response (e.g., a cache warm-up). It runs in the same process and is lost on a crash or restart; when delivery matters (e-mail, payments, webhooks), enqueue a durable job instead.
- Durable jobs: write the job or outbox row in the request's transaction, never enqueue to a broker before it commits, and return `202 Accepted` with a status resource. Pass IDs, not the request's session or ORM objects (`references/workers.md` §6).

#### Database

- **Avoid N+1 Queries:** Use `selectinload()` or `joinedload()` in SQLAlchemy to eager-load relationships.
- **Load Only What You Need:** Use `.options(load_only(...))` to fetch only required columns.
- **Pagination:** Always paginate list endpoints using `limit` / `offset` or cursor-based pagination. Never return unbounded result sets.
- **Indexing:** Add database indexes on foreign keys and filtered columns.
- **Connection Pooling:** Configure a connection pool sized appropriately for your concurrency level.

#### Caching

- **Redis Caching:** Cache expensive, read-heavy query results using `redis-py` (async) or `aiocache`.
- **Cache-Control Headers:** Set appropriate `Cache-Control` headers for public read endpoints.

#### Response

- **Declare a return type or `response_model`:** FastAPI then serialises through Pydantic straight to JSON bytes. `ORJSONResponse` and `UJSONResponse` are deprecated (FastAPI 0.131.0) and no longer needed for speed.
- **Streaming Responses:** Use `StreamingResponse` for large file downloads or server-sent events.

```python
# ✅ Correct: eager loading
async def get_hero_with_team(hero_id: uuid.UUID, db: AsyncSession) -> Hero:
    result = await db.execute(
        select(Hero).where(Hero.id == hero_id).options(selectinload(Hero.team))
    )
    return result.scalar_one_or_none()
```

---

## 11. Application Lifespan & Configuration

- **Use `@asynccontextmanager` Lifespan:** Replace deprecated `@app.on_event` startup/shutdown with the modern `lifespan` context manager to initialize/teardown resources (DB pools, Redis, ML models). Call `await engine.dispose()` on shutdown to release pooled connections.
- **App Factory:** Build the app inside a `create_app()` function rather than a module-level `app = FastAPI()`. The factory is what lets tests build a fresh app per test with `dependency_overrides` instead of mutating a shared global.
- **`pydantic-settings` for Config:** Load all configuration from environment variables with type validation. Never hardcode configuration.

```python
# app/config.py
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env")

    DATABASE_URL: str
    SECRET_KEY: str
    ALLOWED_ORIGINS: list[str] = []
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15

settings = Settings()

# app/main.py
from contextlib import asynccontextmanager

import httpx

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: create shared clients once per process. Schema changes belong to Alembic,
    # never create_all() at startup.
    app.state.http = httpx.AsyncClient(timeout=10)
    try:
        yield
    finally:
        # Shutdown — close clients, then release pooled connections
        await app.state.http.aclose()
        await engine.dispose()


def create_app() -> FastAPI:
    app = FastAPI(title="My App", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.ALLOWED_ORIGINS,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )
    app.include_router(heroes_router, prefix="/api/v1")
    return app


app = create_app()
```

---

## 12. Testing Standards

- **Client choice:** `TestClient` works for `async def` endpoints too; use it as a context manager
  (`with TestClient(app) as client:`) so the app's lifespan runs. Use `httpx.AsyncClient` over
  `ASGITransport` when the *test* itself must `await` (an async DB fixture, concurrent requests).
  `ASGITransport` does not run the lifespan on its own — wrap the app in `asgi-lifespan`'s
  `LifespanManager` whenever lifespan creates resources the endpoints use.
- **Real PostgreSQL for integration tests:** run them against the same database engine and major
  version as production — Testcontainers (`testcontainers[postgres]`) locally, or a CI service
  container. SQLite differs on `TIMESTAMPTZ`, JSONB, `ON CONFLICT`, constraint and locking behaviour,
  so it cannot stand in for PostgreSQL. Create the schema with Alembic (`alembic upgrade head`), the
  same path production uses.
- **Isolation:** each test runs inside a transaction (or savepoint) that is rolled back, so tests
  are order-independent and fast; override `get_db` to hand that session to the app.
- **Fresh app per test:** build it with `create_app()` and `dependency_overrides`; clear the
  overrides afterwards. Never import and mutate a module-level `app`.
- **`factory_boy` + `faker`:** Use factories for test data — avoid raw `insert` calls scattered
  throughout tests.
- **Layers:**
  1. **Unit:** service functions against in-memory fakes of their collaborators — no database.
  2. **Integration:** full HTTP round trip against real PostgreSQL, including one
     object-level-authorization negative test per resource (§7).
  3. **Schema:** Pydantic validation edge cases and malformed input.
- **Coverage:** gate on risk, not a single number — every authorization rule, transaction path and
  error mapping is exercised; track line coverage as a trend, not a target.

```python
# tests/conftest.py — real PostgreSQL, one rolled-back transaction per test, fresh app per test
import pytest
import pytest_asyncio
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from alembic import command
from alembic.config import Config
from testcontainers.postgres import PostgresContainer

from app.dependencies import get_db
from app.main import create_app


@pytest.fixture(scope="session")
def database_url():
    with PostgresContainer("postgres:17", driver="asyncpg") as pg:  # match production's major
        url = pg.get_connection_url()
        cfg = Config("alembic.ini")
        cfg.set_main_option("sqlalchemy.url", url)
        # Needs Alembic's async env.py template (async_engine_from_config + asyncio.run) and an
        # env.py that reads sqlalchemy.url from the config rather than from app Settings —
        # otherwise the migrations run against the wrong database, or fail on the async driver.
        command.upgrade(cfg, "head")  # the same migrations production runs
        yield url


@pytest_asyncio.fixture
async def db_session(database_url):
    engine = create_async_engine(database_url)
    async with engine.connect() as conn:
        trans = await conn.begin()
        session = AsyncSession(bind=conn, join_transaction_mode="create_savepoint")
        yield session
        await session.close()
        await trans.rollback()
    await engine.dispose()


@pytest_asyncio.fixture
async def client(db_session):
    app = create_app()

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    # Runs the app's lifespan for every test. If startup is expensive, build the app once per
    # session and reset dependency_overrides per test instead.
    async with LifespanManager(app) as manager:
        async with AsyncClient(
            transport=ASGITransport(app=manager.app), base_url="http://test"
        ) as ac:
            yield ac
    app.dependency_overrides.clear()
```

`ASGITransport` drives the app in-process — no real socket or server process — and
`dependency_overrides` swaps in the per-test session without touching route code. See
`zeno-stack/zeno-python-testing` for pytest fixture and mocking fundamentals.

```python
# tests/features/heroes/test_router.py
import pytest


# auth_headers and team are conftest fixtures built from factories (one user, one team)
@pytest.mark.asyncio
async def test_create_hero_success(client, auth_headers, team):
    response = await client.post(
        "/api/v1/heroes/",
        json={"name": "Iron Man", "power_level": 3, "team_id": str(team.id)},
        headers=auth_headers,
    )
    assert response.status_code == 201
    assert response.json()["name"] == "Iron Man"
```

---

## 13. API Documentation

- **Automatic OpenAPI:** FastAPI generates OpenAPI 3.x docs automatically. Enrich them proactively.
- **`summary` and `description` on Endpoints:** Add these to every path operation for consumer-friendly docs.
- **`response_description`:** Document the success response in each endpoint.
- **Schema `examples`:** Add `openapi_examples` or `Field(examples=[...])` to schemas for interactive docs.
- **Tags and Descriptions:** Group endpoints by router `tags` and add `openapi_tags` metadata in `main.py`.

```python
@router.get(
    "/{hero_id}",
    response_model=HeroRead,
    summary="Get a hero by ID",
    response_description="The requested hero",
)
async def get_hero(hero_id: uuid.UUID, service: HeroServiceDep) -> HeroRead:
    """Retrieve a single hero resource by its unique identifier."""
    return await service.get_hero(hero_id=hero_id)
```

---

## 14. Deployment & Tooling

#### Production Server

- **Multiple workers:** `uvicorn app.main:app --workers N`, or Gunicorn with `-k uvicorn_worker.UvicornWorker` (package `uvicorn-worker`; `uvicorn.workers` is deprecated since Uvicorn 0.30.0). Async workers start near one per CPU core — measure before raising it; the "2 × cores + 1" rule is for synchronous workers.
- **Docker:** Always containerize the app. Use a multi-stage Dockerfile and a non-root user.

#### Tooling Table

| Tool                  | Purpose                                            |
|-----------------------|----------------------------------------------------|
| `ruff`                | Formatter, linter and import sorter — the one tool (no Black/isort alongside it) |
| `mypy`                | Static type checking                               |
| `pytest-asyncio`      | Async test runner                                  |
| `httpx`               | Async HTTP client for integration tests            |
| `factory_boy`         | Test data factories                                |
| `pydantic-settings`   | Environment variable config management             |
| `alembic`             | Database schema migrations                         |
| `asyncpg`             | High-performance async PostgreSQL driver           |
| `PyJWT`               | JWT encoding/decoding (not `python-jose` — unmaintained, CVE-2024-33663/33664) |
| `pwdlib[argon2]`      | Password hashing (not `passlib` — unmaintained, breaks vs bcrypt ≥ 4.1) |
| `fastapi-limiter`     | Rate limiting via Redis                            |
| `pip-audit`           | Security vulnerability scanning                    |
| `pre-commit`          | Git hook runner for linting/formatting enforcement |

Configure `ruff` (format + lint, including the `I` import rules) and `mypy` in `pyproject.toml`, as the parent `../SKILL.md` specifies. Enforce via `pre-commit` hooks and CI.

---

## 15. Transactional Service Layer & Race-Safe Writes

- **Let the DB enforce uniqueness:** Rely on the database's atomic unique constraint rather than a race-prone application-level "check then insert". Catch `IntegrityError`, roll back, and translate it into a domain exception the router maps to an HTTP status.
- **Constraint must actually exist:** Application-level duplicate handling only works if the underlying column has a unique index (`unique=True` on the mapped attribute). Without the DB constraint, catching `IntegrityError` can't prevent a concurrent race — there is nothing to race against.
- **Deterministic ordering before pagination:** Always apply an explicit `.order_by(...)` before `.offset().limit()` — without it, offset/limit pagination is not guaranteed stable across requests.

```python
# app/features/users/service.py
class DuplicateUserError(Exception):
    """Raised when a unique user field conflicts with an existing row."""


class UserService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def create(self, payload: UserCreate) -> User:
        user = User(email=payload.email, username=payload.username,
                    hashed_password=hash_password(payload.password))
        self.db.add(user)
        try:
            # Rely on the DB's atomic unique constraint rather than a race-prone
            # application-level "check then insert"
            await self.db.commit()
        except IntegrityError as exc:
            await self.db.rollback()
            raise DuplicateUserError from exc
        await self.db.refresh(user)
        return user

    async def list(self, skip: int = 0, limit: int = 20) -> tuple[list[User], int]:
        total = (await self.db.execute(select(func.count(User.id)))).scalar_one()
        # Explicit ordering — without it, offset/limit pagination is not guaranteed stable
        result = await self.db.execute(select(User).order_by(User.id).offset(skip).limit(limit))
        return list(result.scalars()), total
```

The router stays thin: it delegates to the service and translates the small set of domain
exceptions into HTTP status codes (e.g., `DuplicateUserError` → `HTTPException(409)` Conflict). No
business logic in the handler body.

---

## Anti-pattern quick reference

| Anti-pattern | Instead |
|---|---|
| All code in a single `main.py`, organized by file type | Feature/domain structure with `router → service → repository` layers |
| Business logic inside routers | Keep it in `service.py`; routers handle HTTP only |
| Pass-through repositories for trivial queries, or the same query copied across services | A repository only where queries are reused, complex, or need a fake for unit tests |
| Several services each calling `commit()` in one request | One transaction owner: the top-level service method commits once |
| One Pydantic schema reused for Create/Read/Update | Distinct schemas per operation (`HeroCreate`, `HeroRead`, `HeroUpdate`) |
| Returning raw SQLAlchemy models from endpoints | Return a Pydantic `Read` schema (`from_attributes=True`) |
| Blocking calls (`requests.get()`, `time.sleep()`, sync file I/O) inside `async def` | `httpx.AsyncClient`, `asyncio.sleep()`, `aiofiles`, or `asyncio.to_thread` |
| Sharing a DB session across requests | Yield an `AsyncSession` per-request via a dependency |
| Legacy `.query()` API | SQLAlchemy 2.0 style `select(Model).where(...)` |
| `Base.metadata.create_all()` in production | Alembic migrations |
| `allow_origins=["*"]` in production CORS | Explicit `allow_origins` allowlist |
| Secrets hardcoded or committed in `.env` | `pydantic-settings` loading from environment variables |
| Storing plain-text passwords, or hashing with unmaintained `passlib`/`python-jose` | `pwdlib` (Argon2) for hashing, `PyJWT` for tokens |
| Leaking stack traces / verbose error details to clients | Global exception handlers returning safe, sanitized responses |
| N+1 queries and unbounded list responses | Eager-load with `selectinload()`/`joinedload()`; always paginate |
| Deprecated `@app.on_event` startup/shutdown | `@asynccontextmanager` `lifespan` context manager |
| Paginated query with no `ORDER BY` | Explicit `.order_by(Model.id)` before `.offset().limit()` |
| Catching `IntegrityError` with no unique DB constraint backing it | Add `unique=True` on the mapped column; the DB, not the app, must enforce the race-free guarantee |
| Single dependency doing both authentication and authorization | Separate `get_current_user` (401) from `get_current_active_user`/permission check (403) |
| Module-level `app = FastAPI()` mutated by tests | `create_app()` factory + `dependency_overrides` on a fresh app per test |

---

## Pre-flight checklist — run before delivering any FastAPI code

When writing or reviewing FastAPI code, verify:

- [ ] **Layering**: Router → service (→ repository where it earns its place), business logic out of routers, one commit per request by the top-level service method
- [ ] **Schemas**: Separate Create/Read/Update Pydantic models; ORM models never returned directly
- [ ] **Async**: All I/O-bound endpoints are `async def`; no blocking calls inside them
- [ ] **Database**: `AsyncSession` injected per-request; SQLAlchemy 2.0 `select()` style; migrations via Alembic
- [ ] **Dependency injection**: `Depends()` / `Annotated` used for DB sessions, auth, and shared concerns
- [ ] **Routing**: `response_model` and correct `status_code` declared on every endpoint
- [ ] **Auth**: JWT via `OAuth2PasswordBearer`, short-lived access tokens, passwords hashed with `pwdlib` (Argon2)
- [ ] **Object-level authorization**: every id-taking handler loads through a caller-scoped query, returns 404 for others' objects, and has a second-user negative test; server-owned fields absent from write schemas
- [ ] **Security**: No secrets in code, explicit CORS allowlist, no `debug=True` in production
- [ ] **Error handling**: Domain exceptions mapped via global exception handlers; no leaked stack traces
- [ ] **Performance**: N+1 queries avoided (`selectinload`/`joinedload`), list endpoints paginated
- [ ] **Testing**: integration tests against real PostgreSQL (Testcontainers/CI service), one rolled-back transaction per test, fresh `create_app()` with `dependency_overrides`, lifespan run (`TestClient` context manager or `LifespanManager`), risk-based coverage of authz/transaction/error paths
- [ ] **Authn vs authz**: Authentication and authorization are separate dependencies, mapping to 401 vs 403
- [ ] **Pagination stability**: List endpoints have a deterministic `ORDER BY` before offset/limit
- [ ] **Race safety**: Unique-field conflicts rely on a real DB unique constraint, not an app-level precheck
- [ ] **Deployment**: Multi-stage Docker build, non-root user, `uvicorn --workers` or `gunicorn -k uvicorn_worker.UvicornWorker`
