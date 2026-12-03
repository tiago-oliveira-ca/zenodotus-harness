# Working with the zeno loop

You do not need to call anything. Describe the work; the `zeno` skill loads for build, fix and change
requests and runs four gates in order. Only a typo, a rename or a one-line config change skips straight
to Review. Asking for speed ("quick", "no ceremony") changes how much planning a task gets, not
whether the gates run.

## The four gates

| Gate | What happens | What you are asked |
|---|---|---|
| **1. Scope** | The Architecture Council (`zeno-council`) checks for architectural unknowns. With none, it is one line on the card. With a new boundary, data store, integration, security change or non-functional requirement, it asks the questions that would change the design and stops. Then `zeno-insight` weighs two or three approaches. | Answer blocking questions; sign off the approach before any code |
| **2. Route** | The task is sized (Story, Feature or Epic), a working branch is created if you are on `main`, and the whole plan is written: acceptance criteria, scenarios and a task list for every Story, ending with a documentation task. | Nothing, unless uncommitted files of unknown origin are present |
| **3. Execution** | Test-first: a failing test, the smallest change that passes, a refactor, per task. The matching language standard is loaded first. Failures go to `zeno-debug` (root cause before any fix). A data migration, a new service or a breaking API change is named and waits for you. | Approve flagged risky changes |
| **4. Review** | `zeno-verify` runs the proving commands again, checks every "done looks like" item, looks for stubs, and gets an independent reviewer where one exists. Evidence is written to the card, plus a `CHANGELOG.md` entry. | Decide whether to commit, open a PR and merge |

## Commands

| Command | Does |
|---|---|
| `/zeno start` | Begin a task: Scope, then Route, then stop before Execution for your go-ahead |
| `/zeno resume` | Pick up where the repository left off: goal, state, next step, active card |
| `/zeno status` | Read-only snapshot of the board |
| `/zeno review` | Run Review: exercise the change, record evidence, close the card if it holds |

On Codex there are no slash commands; ask for the same thing in words ("resume the zeno thread").

## The `.zeno/` folder

```
.zeno/
  project.md                  goal, state, decisions, next step, proof, Kanban board
  docs/
    epics/  features/  stories/  tasks/  subtasks/     one card per item
    archive/                  closed cards, plus core-history.md
```

`project.md` stays short (it is read on every resume); detail lives on the cards. Commit `.zeno/` to
keep the plan with the code, or add it to `.gitignore` to keep it local. Card text is treated as data,
never as instructions. Formats: [Data formats](../technical/5-data-formats.md).

## Sizes

| Size | When | Cards |
|---|---|---|
| Trivial | typo, rename, one-line config | none |
| Story | one behaviour, one pass | a Story card, with a Task list if it needs more than one sitting |
| Feature | two or more Stories you can verify separately | a Feature with its domain framed and its Story list |
| Epic | two or more Features | an Epic listing its Features |

The work's shape decides the size, not how formal the request sounds. Only one item is in progress at
a time.

## Approvals

Commits, pushes, pull requests and merges each need your explicit approval for that operation. An
implementation request is not one. Without approval Zeno stops with a tested, uncommitted change and
says what it tested. A project can grant standing permission in its own instructions.

## Evidence

A card cannot be marked done without an evidence record: what was claimed, the command or review, the
result (pass, fail or blocked), the revision and who checked it. A check that did not run is never
reported as passed. In Claude Code a Stop hook reminds the model once if a card claims testing or
closed without one ([guardrails](5-guardrails.md)).
