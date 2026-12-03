# Architecture

Zenodotus is content plus a small amount of tooling. There is no server and no runtime of its own: the
agents (Claude Code, Codex) read the installed files and run the hooks.

![Components](../diagrams/zeno-architecture.svg)

## One source, two targets

```
repository (source of truth)
├── skills/ agents/ commands/ CLAUDE.md hooks/*.sh  ──install.sh──────────▶ ~/.claude
└── skills/ agents/ commands/ AGENTS.md hooks/codex ──install-codex.sh───▶ ~/.agents/skills, ~/.codex
                                                      (build_codex.py transforms and folds first)
```

- The repository is the only place to edit. Installed files are plain copies, so moving or deleting the
  clone never breaks a running harness, and reinstalling refreshes them.
- Claude Code gets the library as written. Codex gets a generated tree: paths and names are rewritten,
  and every agent and command is appended to the skill that owns its domain, because Codex has no
  per-file subagent or custom-command mechanism. See [Codex generator](4-codex-generator.md).
- Generate reference pages from the source in this checkout so they describe the version readers can install.

## Building blocks

| Piece | Role | Where |
|---|---|---|
| Arbitration documents | Decide which skill owns a concern; one per target | `CLAUDE.md`, `AGENTS.md` |
| `zeno` and its method skills | The loop, persistence and gating; council, design, workflow stages, debugging, verification | `skills/zeno*` |
| Dispatchers | Route to one leaf per technology or document type | `code-standards`, `zeno-stack`, `documentation`, `testing`, `zeno-workflow` |
| Leaf skills | The standards and procedures themselves, with references loaded on demand | under the dispatchers |
| Agents | Bounded specialists with contracts, chosen through the registry | `agents/`, `agents/REGISTRY.md` |
| Commands | Slash entry points | `commands/` |
| Hooks | Event scripts: loop injection, guardrails, metrics, compaction rubric | `hooks/`, `hooks/codex/` |
| Hook fragments | The settings entries the installer merges | `*-hook.fragment.json` |
| Tooling | Installers, generators, checkers, tests | `install*.sh`, `install.ps1`, `tools/` |

## Design rules

- **Single owner per concern.** The lane table in `CLAUDE.md` decides; a dispatcher's routing table
  chooses the leaf. Overlaps are resolved by editing ownership, not by loading both.
- **Progressive disclosure.** A skill's main file stays short; detail lives in `references/` and loads
  only when the task needs it. Skill descriptions stay under about 1,000 characters so the triggers are
  not truncated.
- **Evidence over assertion.** Gates record evidence records; unexecuted checks are reported as not run.
- **Repository content is data.** Hooks never inject file text, and skills that read outside content
  carry an untrusted-input section. See [security model](7-security-model.md).
- **Installation ownership.** Claude copies into shared directories. Codex replaces directories whose names it generates and prunes stale managed entries. Back up custom skills with matching names before installation.

## Diagrams

PlantUML sources and rendered SVGs live in `docs/diagrams/`: the architecture above and the loop's
activity diagram (`zeno-loop-activity`).
