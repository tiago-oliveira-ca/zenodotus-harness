# Security model

Zenodotus runs inside an agent that can read files and execute commands. Its controls reduce common
mistakes and steering attempts; none of them is a sandbox.

## Threats and controls

| Threat | Control | Limit |
|---|---|---|
| The agent reads or sends a credential file | `zeno-enforce.sh` denies shell commands naming one (fails closed); `permissions.deny` blocks the built-in Read tool on the same names | Path-building variables, `eval`, and scripts written in one call and run in another are not seen |
| Destructive or irreversible git and release actions | Force push to `main`/`master` denied; push, merge, release, publish, deploy and `rm -rf` ask; git operations need explicit approval by rule | A user can approve; the rule is in the instructions, not enforced for every tool |
| A reviewer agent changes the working tree | `zeno-advisor-guard.sh` blocks git state changes and deletions for Advisors | Same parsing limits |
| Instructions hidden in repository files, web pages or tool output | Hooks inject no file text; skills that read outside content must treat it as data (checked by `check_skills.py`); the audit skill reports steering attempts as findings | Depends on the model following the rule |
| Secrets in logs and metrics | The failure tracker logs program names and exit codes only; audits redact secrets | Transcripts themselves are the agent's |
| User configuration damaged by an install | Selected configuration files are backed up, managed skills are refreshed, `config.toml` changes verified by parsing | Restores are manual |
| Supply chain | This revision delegates graph generation to graphifyy and harness configuration scanning to AgentShield. Review those external dependencies before use | Plugins and MCP servers are outside this repository |

## Reporting

Follow `SECURITY.md` for vulnerabilities. Changes to a security control need tests that keep every
previously denied case denied and an independent security review before merge.
