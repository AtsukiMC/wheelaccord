"""Reproduce the December 2026 study with an explicit, resumable local cache."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from time import monotonic, sleep
from typing import Any

from packaging.utils import canonicalize_name
from packaging.version import Version

from wheelaccord import pypi
from wheelaccord.compare import Report, compare
from wheelaccord.model import Artifact, InputError
from wheelaccord.render import html_report, json_report

SNAPSHOT = "d502e930718526669932733ad284d921e2bcd6b315148c810382a9d20113c9e0"
CUTOFF = "2026-12-01"
SIZE = 1000


def select(raw: bytes) -> tuple[Version | None, bytes]:
    """Apply the date cutoff before selecting and comparing a release."""
    index = json.loads(raw)
    wheels = []
    versions = set()
    for entry in index["files"]:
        name = entry["filename"]
        if not name.lower().endswith(".whl") or entry.get("yanked", False) is not False:
            continue
        # PyPI Simple always supplies UTC timestamps ending in Z.
        if not entry["upload-time"].endswith("Z"):
            raise InputError("Expected a UTC upload time")
        if entry["upload-time"][:10] >= CUTOFF:
            continue
        version = Version(name.split("-")[1])
        if version.is_prerelease:
            continue
        versions.add(version)
        wheels.append(entry)
    index["files"] = wheels
    return max(versions, default=None), json.dumps(index).encode()


def read_artifacts(wheels: list[pypi._Wheel], cache: Path, fetch: bool) -> list[Artifact]:
    missing = [wheel for wheel in wheels if not (cache / wheel.digest).is_file()]
    if missing and fetch:
        for item in pypi._artifacts(missing, monotonic() + 120):
            digest = hashlib.sha256(item.metadata).hexdigest()
            if not (cache / digest).exists():
                (cache / digest).write_bytes(item.metadata)
    if missing and not fetch:
        raise InputError("No cached metadata")
    unique: dict[str, bytes] = {}
    for wheel in wheels:
        if wheel.digest not in unique:
            data = (cache / wheel.digest).read_bytes()
            if hashlib.sha256(data).hexdigest() != wheel.digest:
                raise InputError("Invalid cached digest")
            unique[wheel.digest] = data
    return [Artifact(w.filename, unique[w.digest], w.url) for w in wheels]


def measure(
    name: str, cache: Path, fetch: bool, *, reports: list[Report] | None = None
) -> dict[str, Any]:
    index = cache / "index" / (name + ".json")
    if not index.is_file() and fetch:
        # One project at a time. Limit the rate even on a fast CDN.
        sleep(1.0)
        data = pypi._get(
            "pypi.org",
            f"/simple/{name}/",
            pypi._MAX_INDEX_BYTES,
            monotonic() + 120,
            pypi._INDEX_TYPE,
        )
        json.loads(data)
        index.write_bytes(data)
    if not index.is_file():
        raise InputError("No cached index")
    version, filtered = select(index.read_bytes())
    if version is None:
        return {"status": "no-wheel", "wheels": 0}
    wheels = pypi._wheels(filtered, name, version)
    if len(wheels) == 1:
        return {"status": "single", "version": str(version), "wheels": 1}
    artifacts = read_artifacts(wheels, cache / "metadata", fetch)
    report = compare(artifacts)
    if reports is not None:
        reports.append(report)
    return {
        "version": report.version,
        "status": report.status,
        "wheels": report.wheel_count,
        "hashes": len({w.digest for w in wheels}),
        "groups": len(report.groups),
        "fields": sorted({item.field for item in report.differences}),
        "report_sha256": hashlib.sha256(json_report(report).encode()).hexdigest(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ranking", type=Path)
    parser.add_argument("cache", type=Path)
    parser.add_argument("output", type=Path, help="new JSON Lines file")
    parser.add_argument("--html", type=Path, help="also save complete reports in a new HTML file")
    parser.add_argument(
        "--fetch", action="store_true", help="fill missing cache entries over HTTPS"
    )
    args = parser.parse_args()
    if args.output.exists() or (args.html and (args.html.exists() or args.html == args.output)):
        parser.error("choose new and distinct output paths")
    raw = args.ranking.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SNAPSHOT:
        parser.error("unexpected ranking SHA-256")
    projects = [
        canonicalize_name(r["project"], validate=True) for r in json.loads(raw)["rows"][:SIZE]
    ]
    if len(set(projects)) != SIZE:
        parser.error("expected 1,000 unique projects")
    if args.fetch:
        for kind in ("index", "metadata"):
            (args.cache / kind).mkdir(parents=True, exist_ok=True)
    counts: Counter[str] = Counter()
    reports: list[Report] | None = [] if args.html else None
    with args.output.open("x", encoding="utf-8", newline="\n") as output:
        for i, name in enumerate(projects, 1):
            try:
                entry = measure(name, args.cache, args.fetch, reports=reports)
            except (InputError, ValueError, KeyError, IndexError, TypeError) as exc:
                entry = {"status": "error", "reason": str(exc)}
                print(f"unresolved {name}: {exc}", flush=True)
            counts[entry["status"]] += 1
            print(json.dumps({"project": name, **entry}, sort_keys=True), file=output, flush=True)
            if i % 50 == 0:
                print(i, dict(counts), flush=True)
    if counts["error"]:
        return 2
    if reports:
        reports.sort(key=lambda report: (report.status == "agree", report.project))
        with args.html.open("x", encoding="utf-8", newline="\n") as output:
            output.write(html_report(reports))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
