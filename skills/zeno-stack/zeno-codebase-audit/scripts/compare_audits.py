#!/usr/bin/env python3
"""Compare two findings.json files by stable finding id.

    compare_audits.py <earlier.json> <later.json>

Reports new and recurring live IDs, IDs not observed in the later audit, and explicit
terminal statuses. An explicit resolved status is a claim requiring separate verification.
"""

import json
import sys

from validate_findings import problems

LIVE = {"open", "not-resolved", "not-verifiable", "disputed", "deferred"}


def ids(path):
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    if list(problems(data)):
        raise ValueError("invalid findings file")
    return data


def main():
    if len(sys.argv) != 3:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    try:
        old_data, new_data = ids(sys.argv[1]), ids(sys.argv[2])
        if old_data["audit"]["repository"] != new_data["audit"]["repository"]:
            raise ValueError("repositories differ")
        old = {f["id"]: f["status"] for f in old_data["findings"]}
        new = {f["id"]: f["status"] for f in new_data["findings"]}
        before = {key for key, status in old.items() if status in LIVE}
        after = {key for key, status in new.items() if status in LIVE}
    except (OSError, ValueError, KeyError, TypeError):
        print(
            "cannot compare: invalid input or incompatible repositories",
            file=sys.stderr,
        )
        return 1
    print(
        json.dumps(
            {
                "new": sorted(after - before),
                "not_observed": sorted(before - new.keys()),
                "terminal": {
                    status: sorted(key for key in before if new.get(key) == status)
                    for status in ("resolved", "rejected", "merged", "risk-accepted")
                },
                "recurring": sorted(before & after),
            }
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
