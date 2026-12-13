"""Summarize a complete measurement without networking or third-party libraries."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

# SHA-256 of the 1,000 canonical project names in rank order, joined by LF.
COHORT = "1c3ffb7ebbf6acce57e9c29ffff621299f720a419d84a14714f8259b3841cf6c"


def summarize(rows: list[dict[str, Any]]) -> dict[str, int]:
    counts = Counter(row["status"] for row in rows)
    if set(counts) - {"no-wheel", "single", "agree", "differ", "error"}:
        raise ValueError("Unknown measurement status")
    complete = [row for row in rows if row["status"] in {"agree", "differ"}]
    for row in complete:
        if not 1 <= row["groups"] <= row["hashes"] <= row["wheels"] or row["wheels"] < 2:
            raise ValueError(f"Inconsistent counts for {row['project']}")
        if (row["status"] == "agree") != (row["groups"] == 1):
            raise ValueError(f"Inconsistent result for {row['project']}")
    return {
        "projects": len(rows),
        "no_eligible_wheel": counts["no-wheel"],
        "single_wheel": counts["single"],
        "incomplete": counts["error"],
        "releases_compared": len(complete),
        "wheels_compared": sum(row["wheels"] for row in complete),
        "distinct_hashes_summed_per_release": sum(row["hashes"] for row in complete),
        "releases_with_multiple_hashes": sum(row["hashes"] > 1 for row in complete),
        "multiple_hashes_but_one_group": sum(
            row["hashes"] > 1 and row["groups"] == 1 for row in complete
        ),
        "declarations_agree": counts["agree"],
        "declarations_differ": counts["differ"],
    }


def verify_reports(rows: list[dict[str, Any]], html: str) -> None:
    """Check the embedded data as text, without running scripts in the page."""
    prefix = '<script id="data" type="application/json">'
    payload = html.partition(prefix)[2].partition("</script>")[0]
    reports = json.loads(payload)
    expected = {row["project"]: row for row in rows if row["status"] in {"agree", "differ"}}
    for report in reports:
        name = report["project"]
        row = expected.pop(name, None)
        if row is None:
            raise ValueError(f"Unexpected or repeated report for {name}")
        encoded = (json.dumps(report, indent=2) + "\n").encode()
        groups = report["groups"]
        digests = {wheel["metadata_sha256"] for g in groups for wheel in g["wheels"]}
        if (
            hashlib.sha256(encoded).hexdigest() != row["report_sha256"]
            or report["status"] != row["status"]
            or report["version"] != row["version"]
            or report["wheel_count"] != row["wheels"]
            or sum(len(g["wheels"]) for g in groups) != row["wheels"]
            or len(digests) != row["hashes"]
            or len(groups) != row["groups"]
            or sorted({item["field"] for item in report["differences"]}) != row["fields"]
        ):
            raise ValueError(f"Report mismatch for {name}")
    if expected:
        raise ValueError(f"Missing reports for {', '.join(sorted(expected))}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path, help="JSON Lines output of measure.py")
    parser.add_argument("--html", type=Path, help="cross-check every embedded release report")
    args = parser.parse_args()
    rows = [json.loads(line) for line in args.results.read_bytes().splitlines()]
    names = "\n".join(row["project"] for row in rows)
    if hashlib.sha256(names.encode()).hexdigest() != COHORT:
        parser.error("expected the 1,000 sampled projects in the original order")
    if args.html:
        verify_reports(rows, args.html.read_text(encoding="utf-8"))
    print(json.dumps(summarize(rows), indent=2))


if __name__ == "__main__":
    main()
