"""Select public PyPI wheel sets from uv.lock without resolving or executing it."""

from __future__ import annotations

import re
import stat
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from time import sleep
from typing import Any
from urllib.parse import unquote

from packaging.utils import canonicalize_name
from packaging.version import Version

from .compare import Report, compare
from .model import MAX_WHEELS, InputError, parse_filename
from .pypi import fetch_locked, parse_pin

_MAX_LOCK_BYTES = 8 * 1024 * 1024
_MAX_RELEASES = 25
_PYPI = ("https://pypi.org/simple", "https://pypi.org/simple/")
_WHEEL_URL = re.compile(
    r"https://files\.pythonhosted\.org/packages/(?:[A-Za-z0-9_-]+/)*([A-Za-z0-9_.+!%-]+)"
)


@dataclass(frozen=True)
class LockedRelease:
    pin: str
    wheels: dict[str, str]


@dataclass(frozen=True)
class LockPlan:
    releases: tuple[LockedRelease, ...]
    other_sources: int
    too_few_wheels: int
    filtered: int


def _decode(data: bytes) -> dict[str, Any]:
    if sys.version_info >= (3, 11):
        import tomllib

        try:
            return tomllib.loads(data.decode("utf-8"))
        except (ValueError, RecursionError, OverflowError):
            # A parser message can include a private package, URL or token.
            raise InputError("Invalid UTF-8 or TOML in uv.lock") from None
    raise InputError("Reading uv.lock needs Python 3.11 or later (standard library tomllib)")


def _packages(path: Path) -> list[dict[str, Any]]:
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            raise InputError("Expected a regular uv.lock file")
        with path.open("rb") as lock:
            data = lock.read(_MAX_LOCK_BYTES + 1)
    except OSError as exc:
        raise InputError(f"Cannot read lockfile: {exc}") from exc
    if len(data) > _MAX_LOCK_BYTES:
        raise InputError("uv.lock exceeds 8 MiB")
    document = _decode(data)
    version = document.get("version")
    if type(version) is not int or version != 1:
        raise InputError("Expected uv.lock format version 1")
    revision = document.get("revision", 0)
    if type(revision) is not int or revision < 0:
        raise InputError("Expected a non-negative integer revision in uv.lock")
    packages = document.get("package")
    if not isinstance(packages, list) or not all(isinstance(p, dict) for p in packages):
        raise InputError("Expected a list of [[package]] entries in uv.lock")
    return packages


def _locked_wheels(entries: list[Any], identity: tuple[str, Version], index: int) -> dict[str, str]:
    if len(entries) > MAX_WHEELS:
        raise InputError(f"uv.lock package #{index} exceeds {MAX_WHEELS} wheels")
    wheels: dict[str, str] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise InputError(f"Invalid wheel entry in uv.lock package #{index}")
        url = entry.get("url")
        digest = entry.get("hash")
        match = _WHEEL_URL.fullmatch(url) if isinstance(url, str) and len(url) <= 4096 else None
        if (
            not match
            or not isinstance(digest, str)
            or not re.fullmatch("sha256:[0-9a-fA-F]{64}", digest)
        ):
            raise InputError(f"Expected a PyPI wheel URL and SHA-256 in uv.lock package #{index}")
        # Only a basename and digest leave this function. The network reader
        # obtains every URL independently from the public index.
        filename = unquote(match[1])
        try:
            actual = parse_filename(filename)[:2]
        except InputError:
            raise InputError(f"Invalid wheel filename in uv.lock package #{index}") from None
        if actual != identity or filename in wheels:
            raise InputError(f"Mismatched or duplicate wheel in uv.lock package #{index}")
        wheels[filename] = digest.removeprefix("sha256:").lower()
    return wheels


def read_lock(path: Path, *, only: Iterable[str] = ()) -> LockPlan:
    """Perform the complete selection locally, without contacting registries."""
    try:
        requested = {canonicalize_name(name, validate=True) for name in only}
    except ValueError:
        raise InputError("Expected a project name after --only") from None
    selected: dict[tuple[str, Version], LockedRelease] = {}
    seen = set()
    other_sources = too_few = filtered = 0
    for index, package in enumerate(_packages(path), 1):
        source = package.get("source")
        if not isinstance(source, dict) or not source:
            raise InputError(f"Missing source in uv.lock package #{index}")
        if source.get("registry") not in _PYPI:
            other_sources += 1
            continue
        if set(source) != {"registry"}:
            raise InputError(f"Ambiguous source in uv.lock package #{index}")
        name, version = package.get("name"), package.get("version")
        if not isinstance(name, str) or not isinstance(version, str):
            raise InputError(f"Missing name or version in uv.lock package #{index}")
        identity = parse_pin(f"{name}=={version}")
        if identity in seen:
            raise InputError(f"Duplicate PyPI release in uv.lock package #{index}")
        seen.add(identity)
        entries = package.get("wheels", [])
        if not isinstance(entries, list):
            raise InputError(f"Expected a wheel list in uv.lock package #{index}")
        if len(entries) < 2:
            too_few += 1
            continue
        project, release = identity
        if requested and project not in requested:
            filtered += 1
            continue
        wheels = _locked_wheels(entries, identity, index)
        selected[identity] = LockedRelease(f"{project}=={release}", wheels)
    if requested.difference(name for name, _ in selected):
        raise InputError(
            "An --only name has no eligible public multi-wheel entry. Check --preview."
        )
    return LockPlan(
        tuple(selected[key] for key in sorted(selected)), other_sources, too_few, filtered
    )


def compare_lock(plan: LockPlan) -> tuple[Report, ...]:
    """Inspect exactly the planned sets. A partial inspection never returns a verdict."""
    if not plan.releases:
        raise InputError("No public PyPI releases with at least two wheels in this selection")
    if len(plan.releases) > _MAX_RELEASES:
        raise InputError(f"Select at most {_MAX_RELEASES} releases per request with --only NAME")
    reports = []
    for index, release in enumerate(plan.releases):
        if index:
            sleep(1)
        try:
            reports.append(compare(fetch_locked(release.pin, release.wheels)))
        except InputError as exc:
            raise InputError(f"{release.pin}: {exc}") from exc
    return tuple(reports)
