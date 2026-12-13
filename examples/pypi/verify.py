"""Build a standalone casebook from six pinned public releases."""

from __future__ import annotations

import argparse
from hashlib import sha256
from pathlib import Path

from wheelaccord.compare import compare
from wheelaccord.model import InputError
from wheelaccord.pypi import fetch_release
from wheelaccord.render import html_report, json_report

# A hash covers the complete report, including every filename, metadata digest
# and example. Unexpected new uploads must be reviewed before updating a case.
CASES = {
    "openmm==8.3.1": "cece79633243631a9162cecb2158a142caae0221e9a2d9a4f612a7e1ccbadbd9",
    "openmm==8.4.0.post2": "3769db71561d7d40b655914734a107e3e0406efb3dc49f261871cb6150b68b4a",
    "openmm==8.5.0": "fcaf55aed16399635842bbc3f3791b1b7eaa4c0720036d0968f9abbb9f2b4e24",
    "numpy==2.3.2": "16f32aefce6fca663bc8ef57ff1a4c4d91b105ecc4f0835f5330c2b034faf12a",
    "gensim==3.8.3": "c7e363d93341fb52e1b6212a40ded0fbb0e59a6f3776a344e5202e4c1632bf4b",
    "tensorflow==2.17.0": "46f88009b5c25dbf2ee3b52a6af5f7f01ceaf1bbe0c800807c93781f8f867377",
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new .html file")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("choose a new output file")
    reports = []
    for pin, expected in CASES.items():
        try:
            report = compare(fetch_release(pin))
        except InputError as exc:
            raise SystemExit(f"{pin}: {exc}") from exc
        actual = sha256(json_report(report).encode("utf-8")).hexdigest()
        if actual != expected:
            raise SystemExit(f"{pin} changed: expected {expected}, got {actual}")
        print(
            f"{pin:<20}  wheels={report.wheel_count:>3}   groups={len(report.groups)}   {report.status}"
        )
        reports.append(report)
    with args.output.open("x", encoding="utf-8", newline="\n") as output:
        output.write(html_report(reports))


if __name__ == "__main__":
    main()
