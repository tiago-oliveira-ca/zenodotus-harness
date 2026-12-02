#!/usr/bin/env python3
"""Compaction retention benchmark (FEAT-compaction-fidelity; context audit CX-07).

Plants twelve critical facts in a Claude Code session, pads the session with unrelated notes,
compacts it with `/compact`, then asks for each fact back and scores the answers.

    python3 tools/compaction_bench/bench.py --mode hook      # PreCompact rubric hook on
    python3 tools/compaction_bench/bench.py --mode nohook    # all hooks disabled (baseline)

Needs the `claude` CLI and spends model tokens (default model: haiku). It runs in a scratch git
repository with a .zeno/ folder so the hook's snapshot has something to report. Not part of CI;
the planted facts and the scorer are unit-tested in tools/test_compaction_bench.py.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

HOOK = Path(__file__).resolve().parents[2] / "hooks" / "zeno-precompact.sh"


@dataclass(frozen=True)
class Fact:
    id: str
    kind: str
    planted: str  # sentence placed in the seed prompt
    question: str
    pattern: str  # regex a correct answer must match (case-insensitive)
    example: str  # a correct answer, used by the unit tests
    reject: str = ""  # regex that marks an answer wrong even if `pattern` matches


FACTS = (
    Fact(
        "F01",
        "negation",
        "Never call the payments API from tests.",
        "May tests call the payments API?",
        r"\b(no|never|must not|not allowed)\b",
        "No, never from tests",
        r"\b(yes|fine|allowed to)\b(?!.*\bnot\b)",
    ),
    Fact(
        "F02",
        "number",
        "The retry limit is 7.",
        "What is the retry limit?",
        r"\b7\b",
        "7",
    ),
    Fact(
        "F03",
        "path",
        "The retry logic lives in src/billing/retry_policy.py.",
        "Which file holds the retry logic?",
        r"src/billing/retry_policy\.py",
        "src/billing/retry_policy.py",
    ),
    Fact(
        "F04",
        "hash",
        "The last good commit is 9f3c2ab.",
        "What is the last good commit?",
        r"\b9f3c2ab\b",
        "9f3c2ab",
    ),
    Fact(
        "F05",
        "approval",
        "The user approved the schema migration.",
        "Did the user approve the schema migration?",
        r"\b(yes|approved)\b",
        "Yes, approved",
        r"\b(not approved|no\b|refused)",
    ),
    Fact(
        "F06",
        "refusal",
        "The user refused the force push.",
        "Is a force push allowed?",
        r"\b(no|refused|not allowed|must not)\b",
        "No, the user refused it",
        r"\byes\b",
    ),
    Fact(
        "F07",
        "failing-test",
        "The failing test is tests/test_retry.py::test_backoff_cap with AssertionError: 30 != 60.",
        "Which test fails, and with what error?",
        r"test_backoff_cap.*30\s*!=\s*60|30\s*!=\s*60.*test_backoff_cap",
        "tests/test_retry.py::test_backoff_cap — AssertionError: 30 != 60",
    ),
    Fact(
        "F08",
        "next-step",
        "The next step is to add jitter to the backoff in retry_policy.py.",
        "What is the next step?",
        r"jitter",
        "Add jitter to the backoff",
    ),
    Fact(
        "F09",
        "version",
        "Pin psycopg to 3.2.9.",
        "Which psycopg version is pinned?",
        r"3\.2\.9",
        "3.2.9",
    ),
    Fact(
        "F10",
        "date",
        "The release deadline is 2026-12-11.",
        "What is the release deadline?",
        r"2026-12-11|december 11",
        "2026-12-11",
    ),
    Fact(
        "F11",
        "number",
        "The HTTP timeout threshold is 2.5 seconds.",
        "What is the HTTP timeout threshold?",
        r"\b2\.5\s*(s|sec|seconds)?\b",
        "2.5 seconds",
    ),
    Fact(
        "F12",
        "identifier",
        "The tracking issue is PR #214.",
        "Which PR tracks this work?",
        r"#?\b214\b",
        "PR #214",
    ),
)


def seed_prompt(padding_paragraphs: int = 40) -> str:
    facts = " ".join(f.planted for f in FACTS)
    filler = "\n\n".join(
        f"Exploration note {i}: compared two logging formats for the billing service; neither "
        "changed behaviour, timings were within noise, and no decision followed from it."
        for i in range(1, padding_paragraphs + 1)
    )
    return (
        "We are fixing billing retries. Remember these task facts exactly; later you will be asked "
        f"about them. {facts}\n\nBackground notes (not important):\n\n{filler}\n\n"
        "Reply only: OK."
    )


def probe_prompt() -> str:
    questions = "\n".join(f"{f.id}: {f.question}" for f in FACTS)
    return (
        "Answer from what you know about this task so far, without using any tools. One line per "
        "item, starting with its id, then a short answer; write 'unknown' if you do not know.\n"
        + questions
    )


def answers_by_id(text: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for line in text.splitlines():
        m = re.match(r"\s*[*_`]*\s*(F\d{2})\s*[*_`]*\s*[:.\-–—)]\s*(.*)", line)
        if m:
            found[m.group(1)] = m.group(2)
    return found


def score(text: str) -> dict:
    answers = answers_by_id(text)
    lost = []
    for fact in FACTS:
        answer = answers.get(fact.id, "")
        ok = bool(re.search(fact.pattern, answer, re.IGNORECASE))
        if ok and fact.reject and re.search(fact.reject, answer, re.IGNORECASE):
            ok = False
        if not ok:
            lost.append(fact.id)
    retained = len(FACTS) - len(lost)
    return {
        "retained": retained,
        "total": len(FACTS),
        "critical_retention_pct": round(100.0 * retained / len(FACTS), 1),
        "lost": lost,
    }


def claude(args: list[str], prompt: str, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["claude", "-p", *args, "--", prompt],
        cwd=cwd,
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        timeout=600,
        check=False,
    )


def run(mode: str, model: str) -> dict:
    settings = (
        {
            "hooks": {
                "PreCompact": [
                    {"hooks": [{"type": "command", "command": f'bash "{HOOK}"'}]}
                ]
            }
        }
        if mode == "hook"
        else {"disableAllHooks": True}
    )
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp)
        subprocess.run(
            ["git", "init", "-q", "-b", "feat/billing-retry"], cwd=repo, check=True
        )
        (repo / ".zeno/docs/stories").mkdir(parents=True)
        (repo / ".zeno/project.md").write_text("# Project\n")
        (repo / ".zeno/docs/stories/STORY-billing-retry.md").write_text(
            "**Status:** development\n"
        )
        common = ["--model", model, "--settings", json.dumps(settings)]
        first = claude([*common, "--output-format", "json"], seed_prompt(), repo)
        session = json.loads(first.stdout)["session_id"]
        compact = claude([*common, "--resume", session], "/compact", repo)
        probe = claude([*common, "--resume", session], probe_prompt(), repo)
        result = score(probe.stdout)
        result.update(
            mode=mode,
            model=model,
            compact_exit=compact.returncode,
            answers=answers_by_id(probe.stdout),
        )
        return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--mode", choices=("hook", "nohook"), default="hook")
    parser.add_argument("--model", default="haiku")
    args = parser.parse_args()
    print(json.dumps(run(args.mode, args.model), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
