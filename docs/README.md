# Zenodotus documentation

Start with the user guide; use the reference to look something up; read the technical guide before
changing the library. For a short tour, see [USAGE.md](../USAGE.md).

This checkout still uses external Graphify and AgentShield integrations. Its functionality catalogs below are generated from its own source.

## User guide

1. [Getting started](user-guide/1-getting-started.md): requirements, install, what changes, settings, update, uninstall
2. [Working with the zeno loop](user-guide/2-working-with-zeno.md): the four gates, `/zeno`, `.zeno/`, sizes, approvals, evidence
3. [Skills, agents and commands](user-guide/3-skills-agents-commands.md): how the right one is chosen and how to call one
4. [Reviews and audits](user-guide/4-reviews-and-audits.md): codebase audit, production audit, security, disagreements
5. [Guardrails you will notice](user-guide/5-guardrails.md): what each hook does to your session
6. [Using Zenodotus with Codex](user-guide/6-codex.md): differences, first run, compaction prompt
7. [Troubleshooting](user-guide/7-troubleshooting.md)

## Reference (generated)

- [Skills](reference/skills.md): every skill with what it does and its triggers
- [Agents](reference/agents.md): tier, model, tools and purpose
- [Commands](reference/commands.md): arguments and purpose
- [Hooks](reference/hooks.md): which event runs each script

Regenerate with `python3 tools/docs/build_reference.py`; `tools/test_docs.py` fails when a page is stale.

## Technical guide

1. [Architecture](technical/1-architecture.md): one source, two targets, building blocks, design rules
2. [Installers](technical/2-installation.md): what each step of `install.sh` and `install-codex.sh` does
3. [Hook contracts](technical/3-hooks.md): inputs, outputs, state and failure policy of every hook
4. [Codex generator](technical/4-codex-generator.md): transforms, the fold map, the compaction prompt
5. [Data formats](technical/5-data-formats.md): cards, evidence records, audit findings, metrics, `config.toml` block
6. [Quality checks and CI](technical/6-quality-and-ci.md): what each check enforces, evaluations, delivery rules
7. [Security model](technical/7-security-model.md): threats, controls and their limits

Also: [CONTRIBUTING.md](../CONTRIBUTING.md), [SECURITY.md](../SECURITY.md), [CHANGELOG.md](../CHANGELOG.md).
