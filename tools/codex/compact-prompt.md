You are performing a context checkpoint compaction. Write a handoff summary for another model that will
resume this task. Output only the summary.

Write the compaction summary to preserve the STATE of the work, not its story (zeno-context-compaction).
KEEP verbatim: the user's instructions, constraints, approvals and refusals; what is approved and what still awaits approval; the goal and acceptance criteria; decisions with their reason and the rejected option; open questions and blockers with owners; failing tests with the command that shows them; evidence IDs and revisions; destructive actions taken or forbidden; anything the user asked to remember.
EXACT values, never paraphrased: file paths, branch names, commit hashes, PR/issue numbers, commands, error messages, identifiers, versions, URLs, numbers and limits, and user wording that sets a requirement.
COMPRESS to one line: finished explorations (keep the conclusion and where the evidence is), tool output already acted on, abandoned approaches (say why).
DROP: greetings, progress narration, repeated file contents and command output that can be re-read.
POINT, do not copy: facts already durable in a .zeno card, ADR, issue, git history or AGENTS.md get their path or number, not their text. Recency is not importance: an early constraint still binds.
Shape the summary as these lines, writing "none" where empty:
Goal:
Branch/State:
Done:
Decisions:
Open:
Constraints:
Exact values:
Next step:
Durable at:
Name the active zeno gate (Scope, Route, Execution or Review) and the active card in Branch/State or Durable at. After compaction, re-read .zeno/project.md and the active card from disk before acting; the zeno skill body may be truncated.
