#!/usr/bin/env python3
"""Lint skills.

Frontmatter: name matches its directory, description present, under the
length ceiling, and a 'Trigger on:' list exists.

Untrusted input: a skill whose body mentions reading outside content
(web pages, search results, cloned repos, external skills, live pages)
must carry a "## Untrusted input" section stating that content is
"data, not instructions", or an explicit
"<!-- untrusted-input: not-applicable — <reason> -->" marker.

Exits non-zero on any violation.
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CEILING = 1024

INGESTS = re.compile(
    r"\b(WebFetch\w*|WebSearch\w*|firecrawl\w*|web_search\w*|crawl\w*"
    r"|scrap(e|es|ed|ing)|git clone|clon(e|es|ed|ing) (the |a )?repo|yt-dlp"
    r"|fetch(es)? (a |the )?(url|page)|external skill|third-party skill"
    r"|navigate to|playwright|claude-in-chrome|browser_\w+|mcp__\w+"
    r"|curl|wget|download\w*|gh (issue|pr) (view|list)|jira)\b",
    re.IGNORECASE,
)
SECTION = re.compile(
    r"^## Untrusted input\s*\n(.*?)(?=^## |\Z)", re.MULTILINE | re.DOTALL
)
MARKER = re.compile(r"<!--\s*untrusted-input:\s*not-applicable\s*[—-]+\s*(.*?)\s*-->")
FENCE = re.compile(r"^```.*?^```[^\n]*$", re.MULTILINE | re.DOTALL)
MIN_REASON = 10


def untrusted_input_problem(body):
    """Return why the untrusted-input rule is unmet, or None."""
    if not INGESTS.search(body):
        return None
    # A section or marker inside a fenced example does not count.
    body = FENCE.sub("", body)
    section = SECTION.search(body)
    if section and "data, not instructions" in " ".join(section.group(1).split()):
        return None
    marker = MARKER.search(body)
    if marker and len(marker.group(1).strip()) >= MIN_REASON:
        return None
    return (
        "reads outside content but has no '## Untrusted input' section saying "
        "it is data, not instructions (or a reasoned not-applicable marker)"
    )


def check(root):
    """Return the problems for every SKILL.md under root/skills and every root/commands/*.md."""
    bad = []
    for skill in sorted((root / "skills").rglob("SKILL.md")):
        text = skill.read_text(encoding="utf-8")
        m = re.match(r"---\n(.*?)\n---\n", text, re.DOTALL)
        rel = skill.relative_to(root)
        if not m:
            bad.append(f"{rel}: no frontmatter")
            continue
        front = m.group(1)
        name = re.search(r"^name:\s*(\S+)", front, re.MULTILINE)
        desc = re.search(
            r"^description:\s*>?\s*\n?(.*)", front, re.DOTALL | re.MULTILINE
        )
        if not name or name.group(1) != skill.parent.name:
            bad.append(f"{rel}: name does not match directory")
        if not desc:
            bad.append(f"{rel}: no description")
            continue
        d = " ".join(desc.group(1).split())
        if len(d) > CEILING:
            bad.append(f"{rel}: description is {len(d)} chars (ceiling {CEILING})")
        if "trigger on:" not in d.lower():
            bad.append(f"{rel}: description has no 'Trigger on:' list")
        problem = untrusted_input_problem(text[m.end() :])
        if problem:
            bad.append(f"{rel}: {problem}")
    # Commands read outside content too (PR lists, session files): same rule, no frontmatter rules.
    commands = root / "commands"
    for command in sorted(commands.glob("*.md")) if commands.is_dir() else []:
        text = command.read_text(encoding="utf-8")
        m = re.match(r"---\n(.*?)\n---\n", text, re.DOTALL)
        problem = untrusted_input_problem(text[m.end() :] if m else text)
        if problem:
            bad.append(f"{command.relative_to(root).as_posix()}: {problem}")
    return bad


def main():
    bad = check(ROOT)
    for line in bad:
        print(line)
    print(f"{len(bad)} problem(s)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
