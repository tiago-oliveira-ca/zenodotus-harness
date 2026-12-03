# Skills, agents and commands

## How the right skill is chosen

A skill loads when its description matches your request, or when you name it ("use the postgres
patterns skill"). When two could apply, the arbitration document decides: `CLAUDE.md` for Claude Code,
`AGENTS.md` for Codex. Its lane table names one owner per concern, and an owner wins even when another
skill's name sounds closer.

Most technology guidance sits behind a dispatcher that routes to the matching leaf:

| Dispatcher | Routes to |
|---|---|
| `code-standards` | How code is written per language and framework: Python (FastAPI, Django REST, Airflow), Rust, Go, TypeScript and Angular, Swift, R, PostgreSQL, Oracle PL/SQL, RabbitMQ, JSON Schema, and language-neutral architecture |
| `zeno-stack` | Stack and production topics: React, Postgres operations, Redis, Docker, Kubernetes, deployment, testing execution, accessibility, security review, git and GitHub, audits, and the harness's own maintenance |
| `documentation` | Delivery documents from business requirements to architecture decision records, runbooks and postmortems |
| `testing` | Test specification documents (not test code) |
| `zeno-workflow` | The loop's planning and test-first stages (DDD, FDD, ATDD, BDD, TDD) |

Test code belongs to the `zeno-stack` testing leaves; test documents to `testing`. Every skill with
its triggers: [reference/skills.md](../reference/skills.md).

## Agents (Claude Code)

Agents are specialists with a written contract: what they own, what they hand off, which tools they
may use and how they prove their work. The loop picks the smallest sufficient set from
`agents/REGISTRY.md` at Scope and asks a reviewer for an independent pass at Review.

- **Advisor** agents only read. Those that may run shell commands are additionally guarded by a hook
  that blocks git state changes and deletions.
- **Owner** agents may edit within their contract.
- `zeno-repo-map` and `zeno-call-sites` are cheap orientation helpers (layout; every use of a symbol).

You can ask for one directly ("have the python reviewer check this diff"). The full list:
[reference/agents.md](../reference/agents.md). On Codex there are no agents; their guidance is folded
into the skill that owns the domain.

## Commands (Claude Code)

Commands are typed with a slash. The most used:

| Command | Use it to |
|---|---|
| `/zeno` | Run or resume the loop |
| `/docs-drift` | Find documentation that no longer matches changed code |
| `/security-scan` | Review the harness configuration, or application code |
| `/python-review`, `/react-review`, `/fastapi-review` | Get a language review |
| `/cost-report`, `/model-route` | See spend from the cost log; pick a model tier for a task |
| `/save-session`, `/resume-session`, `/sessions` | Keep and restore session notes |
| `/skill-evals` | Run a skill's evaluation suite |

All of them: [reference/commands.md](../reference/commands.md).

## Writing or changing a skill

Read `skills/_skill-template.md` first, check `zeno-stack/zeno-find-skills` for an existing owner, and
nest technology skills under their dispatcher. The rules the checker enforces are in
[Quality checks and CI](../technical/6-quality-and-ci.md). Restart the session after a change.
