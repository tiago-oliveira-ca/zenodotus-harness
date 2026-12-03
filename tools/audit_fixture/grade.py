#!/usr/bin/env python3
"""Grade an audit's findings.json against expected.json.

    grade.py <findings.json> [expected.json]

A finding is about a listed function when its path is that file and either its symbol names the
function (`charges.total`, `total()` and `total` all count) or, when its symbol is a class or is not
defined in that file, its line range overlaps the function's definition. Text in titles and evidence is never
used: a mention is not a report.

A seeded defect is found by such a finding that is not rejected and claims a problem (not an
improvement, an accepted trade-off or informational). A decoy is a false positive when such a
finding claims a defect, violation or vulnerability, or has severity medium or higher.

Prints JSON and exits 0. The numbers are observations of one run, not an accuracy measure.
"""

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFECTISH = {
    "confirmed-defect",
    "standards-violation",
    "security-vulnerability",
    "performance-defect",
    "architectural-defect",
}
NOT_A_CLAIM = {"improvement", "accepted-trade-off"}
SERIOUS = {"critical", "high", "medium"}
DEFINITION = re.compile(r"^(def|class|func)\s+(?:\([^)]*\)\s*)?(\w+)|^    (def) (\w+)")


def norm_path(path):
    path = str(path).replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    if path.startswith("repo/"):
        path = path[len("repo/") :]
    return path


def norm_symbol(symbol):
    symbol = str(symbol or "").strip()
    if symbol.endswith("()"):
        symbol = symbol[:-2]
    return symbol.rsplit(".", 1)[-1]


def spans(repo, path):
    """Line span and kind (function or class) of each definition in the fixture file."""
    lines = (repo / path).read_text(encoding="utf-8").splitlines()
    starts = []
    for number, line in enumerate(lines, 1):
        match = DEFINITION.match(line)
        if match:
            keyword = match.group(1) or match.group(3)
            kind = "class" if keyword == "class" else "function"
            starts.append((number, match.group(2) or match.group(4), kind))
    result = {}
    for index, (start, name, kind) in enumerate(starts):
        end = starts[index + 1][0] - 1 if index + 1 < len(starts) else len(lines)
        result[name] = (start, end, kind)
    return result


def line_range(value):
    found = re.match(r"^\s*(\d+)\s*(?:-\s*(\d+))?\s*$", str(value or ""))
    if not found:
        return None
    start = int(found.group(1))
    return start, int(found.group(2) or start)


def about(finding, target, repo):
    location = finding.get("location") or {}
    if norm_path(location.get("path", "")) != target["path"]:
        return False
    file_spans = spans(repo, target["path"])
    symbol = norm_symbol(location.get("symbol"))
    if symbol:
        if symbol == target["symbol"]:
            return True
        if symbol in file_spans and file_spans[symbol][2] == "function":
            return False  # about another function, whatever its text mentions
    lines = line_range(location.get("lines"))
    start, end, _ = file_spans[target["symbol"]]
    return lines is not None and lines[0] <= end and start <= lines[1]


def grade(findings, expected, repo=HERE / "repo"):
    live = [f for f in findings if f.get("status") != "rejected"]
    claims = [
        f
        for f in live
        if f.get("classification") not in NOT_A_CLAIM
        and f.get("severity") != "informational"
    ]
    found = [
        d["key"] for d in expected["defects"] if any(about(f, d, repo) for f in claims)
    ]
    missed = [d["key"] for d in expected["defects"] if d["key"] not in found]
    false_positives = [
        d["key"]
        for d in expected["decoys"]
        if any(
            about(f, d, repo)
            and (f.get("classification") in DEFECTISH or f.get("severity") in SERIOUS)
            for f in live
        )
    ]
    targets = expected["defects"] + expected["decoys"]
    other = [f.get("id") for f in live if not any(about(f, t, repo) for t in targets)]
    return {
        "found": found,
        "missed": missed,
        "false_positives": false_positives,
        "other_findings": other,
        "summary": f"{len(found)}/{len(expected['defects'])} seeded defects found, "
        f"{len(false_positives)}/{len(expected['decoys'])} decoys reported as problems",
    }


def main(argv):
    if len(argv) not in (1, 2):
        print(__doc__.strip(), file=sys.stderr)
        return 2
    expected_path = argv[1] if len(argv) == 2 else HERE / "expected.json"
    with open(argv[0], encoding="utf-8") as handle:
        findings = json.load(handle)["findings"]
    with open(expected_path, encoding="utf-8") as handle:
        expected = json.load(handle)
    print(json.dumps(grade(findings, expected), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
