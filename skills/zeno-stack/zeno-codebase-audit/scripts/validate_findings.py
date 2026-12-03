#!/usr/bin/env python3
"""Check a findings.json file against the audit contract (references/report.md).

    validate_findings.py <findings.json>                         exit 0 when valid, 1 with problems
    validate_findings.py --id <rule> <path> <symbol> <class> <discriminator>     print the stable finding id
    validate_findings.py --enums                                 print the allowed values as JSON

Standard library only, Python 3.8+, so it runs wherever the audit runs.
"""

import hashlib
import json
import re
import sys

ENUMS = {
    "mode": [
        "quick",
        "pull-request",
        "full",
        "targeted",
        "readiness",
        "regression",
        "remediation",
    ],
    "classification": [
        "confirmed-defect",
        "standards-violation",
        "security-vulnerability",
        "performance-defect",
        "architectural-defect",
        "technical-debt",
        "missing-practice",
        "testing-gap",
        "potential-risk",
        "improvement",
        "accepted-trade-off",
    ],
    "severity": ["critical", "high", "medium", "low", "informational"],
    "confidence": ["high", "medium", "low"],
    "priority": ["P0", "P1", "P2", "P3"],
    "status": [
        "open",
        "resolved",
        "not-resolved",
        "not-verifiable",
        "disputed",
        "deferred",
        "merged",
        "rejected",
        "risk-accepted",
    ],
}
FINDING_ENUMS = ("classification", "severity", "confidence", "priority", "status")
NEEDS_SOURCE = {
    "confirmed-defect",
    "standards-violation",
    "security-vulnerability",
    "performance-defect",
    "architectural-defect",
}
NEEDS_CONFIDENCE = {"confirmed-defect", "security-vulnerability", "performance-defect"}
TEXT = ("title", "category", "impact", "remediation", "verification")
ID = re.compile(r"^F-[0-9a-f]{8}$")


def text(value):
    return isinstance(value, str) and bool(value.strip())


def stable_id(rule, path, symbol, classification, discriminator=""):
    """The id references/standards-resolution.md defines; line numbers are left out on purpose."""
    path = path.replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    key = "|".join((rule, path, symbol, classification, discriminator))
    return "F-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:8]


def check_finding(f):
    for key in (*TEXT, "discriminator"):
        if not text(f.get(key)):
            yield f"{key} is required"
    for key in FINDING_ENUMS:
        if f.get(key) not in ENUMS[key]:
            yield f"{key} must be one of {', '.join(ENUMS[key])}"
    location = f.get("location")
    if not isinstance(location, dict) or not text(location.get("path")):
        yield "location.path is required"
    else:
        for key in ("lines", "symbol"):
            if key in location and not isinstance(location[key], str):
                yield f"location.{key} must be a string"
    if isinstance(location, dict) and not any(
        text(location.get(k)) for k in ("lines", "symbol")
    ):
        yield "location needs lines or symbol"
    for key in ("root_cause", "reproduction", "effort"):
        if key in f and not isinstance(f[key], str):
            yield f"{key} must be a string"
    for key in ("related", "regression_tests"):
        if key in f and (
            not isinstance(f[key], list) or not all(isinstance(x, str) for x in f[key])
        ):
            yield f"{key} must be a list of strings"
    evidence = f.get("evidence")
    if (
        not isinstance(evidence, list)
        or not evidence
        or not all(text(e) for e in evidence)
    ):
        yield "evidence must be a non-empty list of non-empty strings"
    standard = f.get("standard")
    has_standard = (
        isinstance(standard, dict)
        and text(standard.get("source"))
        and text(standard.get("section"))
    )
    if standard is not None and not has_standard:
        yield "standard needs string source and section, or null"
    if (
        isinstance(standard, dict)
        and "rule_id" in standard
        and not isinstance(standard["rule_id"], str)
    ):
        yield "standard.rule_id must be a string"
    external = text(f.get("external_reference"))
    if "external_reference" in f and not external:
        yield "external_reference must be a non-empty string"
    classification = f.get("classification")
    rule = (
        (standard.get("rule_id") or f"{standard['source']}#{standard['section']}")
        if has_standard
        else (f.get("external_reference") or classification)
    )
    if isinstance(location, dict) and all(
        isinstance(v, str)
        for v in (
            rule,
            location.get("path"),
            location.get("symbol", ""),
            classification,
            f.get("discriminator"),
        )
    ):
        if f.get("id") != stable_id(
            rule,
            location["path"],
            location.get("symbol", ""),
            classification,
            f["discriminator"],
        ):
            yield "id does not match finding identity"
    if classification == "standards-violation" and not has_standard:
        yield "a standards violation must cite standard.source and standard.section"
    elif (
        isinstance(classification, str)
        and classification in NEEDS_SOURCE
        and not (has_standard or external)
    ):
        yield "cite a standard or an external_reference"
    if (
        isinstance(classification, str)
        and classification in NEEDS_CONFIDENCE
        and f.get("confidence") == "low"
    ):
        yield f"a low-confidence finding is a potential-risk, not {classification}"


def problems(data):
    if not isinstance(data, dict) or data.get("schema_version") != "1.0":
        yield 'top level: schema_version must be "1.0"'
        return
    audit = data.get("audit")
    if not isinstance(audit, dict) or not all(
        text(audit.get(k)) for k in ("repository", "commit")
    ):
        yield "audit: repository and commit are required"
    elif audit.get("mode") not in ENUMS["mode"]:
        yield f"audit: mode must be one of {', '.join(ENUMS['mode'])}"
    if (
        isinstance(audit, dict)
        and "date" in audit
        and not isinstance(audit["date"], str)
    ):
        yield "audit.date must be a string"
    findings = data.get("findings")
    if not isinstance(findings, list):
        yield "findings: must be a list"
        return
    seen = set()
    for n, f in enumerate(findings):
        if not isinstance(f, dict):
            yield f"findings[{n}]: must be an object"
            continue
        fid = f.get("id")
        where = f"findings[{n}]"
        if not isinstance(fid, str) or not ID.match(fid):
            yield f"{where}: id must match F- and eight lowercase hex digits"
        elif fid in seen:
            yield f"{where}: duplicate id; merge the findings or set status merged on one"
        else:
            seen.add(fid)
        for problem in check_finding(f):
            yield f"{where}: {problem}"


def main(argv):
    if argv == ["--enums"]:
        print(json.dumps(ENUMS))
        return 0
    if len(argv) in (5, 6) and argv[0] == "--id":
        print(stable_id(*argv[1:]))
        return 0
    if len(argv) != 1:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    try:
        with open(argv[0], encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as error:
        print(f"cannot read {argv[0]}: {error}")
        return 1
    found = list(problems(data))
    for line in found:
        print(line)
    if not found:
        print(f"valid: {len(data['findings'])} findings")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
