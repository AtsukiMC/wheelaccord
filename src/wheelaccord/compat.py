"""Find wheels by PyPI file tags and Requires-Python, without fetching artifacts."""

from __future__ import annotations

import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from functools import lru_cache
from itertools import chain
from time import monotonic
from typing import Literal

from packaging import tags
from packaging.specifiers import SpecifierSet
from packaging.tags import Tag
from packaging.utils import parse_sdist_filename
from packaging.version import Version

from . import pypi
from .model import InputError, parse_filename

TARGETS = ("windows-x64", "windows-arm64", "macos-arm64", "macos-x64", "linux-x64", "linux-arm64")
Status = Literal["match", "missing", "no-stable", "yanked", "no-wheel", "python", "tags"]


@dataclass(frozen=True)
class Compatibility:
    """A wheel search result. A replacement never changes the original status."""

    project: str
    requested: str
    pin: str | None
    python: str
    target: str
    status: Status
    wheel_count: int
    matches: tuple[str, ...]
    replacement: str | None
    replacement_wheel: str | None
    schema_version: int = 1


def _platforms(target: str | None) -> tuple[str, ...]:
    if target is None:
        return tuple(tags.platform_tags())
    system, arch = target.split("-")
    if system == "windows":
        return ("win_amd64" if arch == "x64" else "win_arm64",)
    if system == "macos":
        return tuple(tags.mac_platforms((15, 0), "x86_64" if arch == "x64" else "arm64"))

    # Model glibc 2.36. x86_64 predates aarch64 in the manylinux standards.
    cpu = "x86_64" if arch == "x64" else "aarch64"
    legacy = {17: "manylinux2014", 12: "manylinux2010", 5: "manylinux1"}
    platforms = [f"linux_{cpu}"]
    for minor in range(36, 4 if arch == "x64" else 16, -1):
        platforms.append(f"manylinux_2_{minor}_{cpu}")
        if minor in legacy:
            platforms.append(f"{legacy[minor]}_{cpu}")
    return tuple(platforms)


def validate_target(*, python: str | None = None, target: str | None = None) -> None:
    """Reject invalid explicit selectors before any project name is sent to PyPI."""
    if target is not None and target not in TARGETS:
        raise InputError(f"Expected one of these targets: {', '.join(TARGETS)}")
    if python is not None and not re.fullmatch(
        r"3\.(?:[89]|1[0-5])(?:\.(?:0|[1-9][0-9]{0,2}))?", python
    ):
        raise InputError("Expected Python 3.8 through 3.15, e.g. 3.13 or 3.13.2")


def _runtime(python: str | None, target: str | None) -> tuple[str, dict[Tag, int]]:
    validate_target(python=python, target=target)
    if python is None:
        python = ".".join(map(str, sys.version_info[:3]))
        if target is None:
            return python, {tag: i for i, tag in enumerate(tags.sys_tags())}
    if python.count(".") == 1:
        python += ".0"
    version = Version(python)
    pair = (version.major, version.minor)
    interpreter = f"cp{version.major}{version.minor}"
    platforms = _platforms(target)
    # Passing the ABI explicitly avoids inheriting a debug or free-threaded
    # host ABI when looking up a different standard CPython installation.
    supported = chain(
        tags.cpython_tags(pair, abis=[interpreter], platforms=platforms),
        tags.compatible_tags(pair, interpreter=interpreter, platforms=platforms),
    )
    return python, {tag: i for i, tag in enumerate(supported)}


@dataclass
class _Release:
    available: bool = False
    wheels: dict[str, object] = field(default_factory=dict)


def _version(filename: str, project: str) -> Version | None:
    # A project can still have historic, non-PEP-440 files. Only look at a
    # wheel's tags when testing that release, after inspecting the version.
    if len(filename) > 512:
        raise InputError("Oversized PyPI filename")
    try:
        if filename.lower().endswith(".whl"):
            return Version(filename[:-4].partition("-")[2].partition("-")[0])
        if filename.endswith((".tar.gz", ".zip")):
            name, version = parse_sdist_filename(filename)
            if name == project:
                return version
    except ValueError:
        return None
    return None


def _releases(index: bytes, name: str) -> dict[Version, _Release]:
    data = pypi._project_data(index, name)
    releases: dict[Version, _Release] = {}
    # Simple has no prescribed ordering. Pick a consistent representative
    # for equivalent spellings such as 1 and 1.0, including across replays.
    previous = None
    for filename, entry in sorted(pypi._all_files(data), key=lambda item: item[0]):
        if filename == previous:
            raise InputError("Duplicate PyPI filename")
        previous = filename
        version = _version(filename, name)
        if version is None:
            continue
        if version not in releases:
            releases[version] = _Release()
        release = releases[version]
        yanked = entry.get("yanked", False)
        if yanked is True or isinstance(yanked, str):
            continue
        if yanked is not False:
            raise InputError("Invalid PyPI yanked flag")
        release.available = True
        if filename.lower().endswith(".whl"):
            release.wheels[filename] = entry.get("requires-python")

    # API 1.1+ may also list versions with no associated files. Preserve these
    # as known releases without wheels, but never reactivate a yanked release.
    versions = data.get("versions", [])
    if not isinstance(versions, list):
        raise InputError("Invalid PyPI version list")
    if any(not isinstance(text, str) or len(text) > 512 for text in versions):
        raise InputError("Invalid PyPI version entry")
    for text in sorted(versions):
        try:
            version = Version(text)
        except ValueError:
            continue
        if version not in releases:
            releases[version] = _Release(available=True)
    return releases


def _stable(releases: dict[Version, _Release]) -> list[Version]:
    return sorted(
        v for v, r in releases.items() if r.available and not v.is_prerelease and not v.local
    )


@lru_cache(maxsize=256)
def _constraint(value: str) -> SpecifierSet:
    # SpecifierSet discards empty clauses. Core Metadata permits only a
    # trailing comma. Older packaging also accepts a bare === operator.
    if not value.replace("\t", " ").isprintable() or any(
        part.strip() in ("", "===") for part in value.strip().removesuffix(",").split(",")
    ):
        raise ValueError
    spec = SpecifierSet(value)
    for clause in spec:
        if clause.operator != "===":
            # packaging may defer parsing very large numeric components
            # until hashing or comparison. Fail here with the filename.
            Version(clause.version.removesuffix(".*"))
    return spec


def _wheels(
    release: _Release, name: str, version: Version
) -> Iterator[tuple[str, frozenset[Tag], SpecifierSet | None]]:
    for filename, value in release.wheels.items():
        project, actual, wheel_tags = parse_filename(filename)
        if (project, actual) != (name, version):
            raise InputError(f"Unexpected PyPI wheel: {filename}")
        try:
            if value is not None and (not isinstance(value, str) or len(value) > 8192):
                raise ValueError
            constraint = _constraint(value) if value is not None else None
        except ValueError:
            raise InputError(f"Invalid Requires-Python for {filename}") from None
        yield filename, wheel_tags, constraint


def _matches(
    release: _Release,
    name: str,
    version: Version,
    python: str,
    ranks: dict[Tag, int],
) -> tuple[Status, tuple[str, ...]]:
    if not release.available:
        return "yanked", ()
    if not release.wheels:
        return "no-wheel", ()
    matches = []
    any_tag = any_python = False
    for filename, wheel_tags, spec in _wheels(release, name, version):
        rank = min((ranks[t] for t in wheel_tags if t in ranks), default=None)
        any_tag |= rank is not None
        if spec is not None and not spec.contains(python, prereleases=True):
            continue
        any_python = True
        if rank is not None:
            matches.append((rank, filename))
    if matches:
        return "match", tuple(filename for _, filename in sorted(matches))
    if any_tag or not any_python:
        return "python", ()
    return "tags", ()


def _search(
    index: bytes,
    name: str,
    pin: Version | None,
    python: str,
    target: str | None,
    ranks: dict[Tag, int],
) -> Compatibility:
    releases = _releases(index, name)
    stable = _stable(releases)
    version = pin if pin is not None else max(stable, default=None)
    requested = name if pin is None else f"{name}=={pin}"
    status: Status = "no-stable"
    wheel_count = 0
    matches: tuple[str, ...] = ()
    replacement = replacement_wheel = None
    if version is not None:
        status = "missing"
        if version in releases:
            release = releases[version]
            wheel_count = len(release.wheels)
            status, matches = _matches(release, name, version, python, ranks)
        if not matches:
            # Minimize the change in the direction of an upgrade. Only look
            # backwards if no newer stable release offers a matching wheel.
            newer = (v for v in stable if v > version)
            older = (v for v in reversed(stable) if v < version)
            for candidate in chain(newer, older):
                try:
                    _, files = _matches(releases[candidate], name, candidate, python, ranks)
                except InputError:
                    # Do not suggest a pin that would fail direct inspection.
                    continue
                if files:
                    replacement = f"{name}=={candidate}"
                    replacement_wheel = files[0]
                    break
    return Compatibility(
        name,
        requested,
        f"{name}=={version}" if version is not None else None,
        python,
        target or "host",
        status,
        wheel_count,
        matches,
        replacement,
        replacement_wheel,
    )


def parse_query(query: str) -> tuple[str, Version | None]:
    if "=" in query:
        return pypi.parse_pin(query)
    return pypi._project_name(query), None


def find(query: str, *, python: str | None = None, target: str | None = None) -> Compatibility:
    """Search the public PyPI Simple index once. No file URL is requested."""
    name, pin = parse_query(query)
    python, ranks = _runtime(python, target)
    index = pypi._index(name, monotonic() + pypi._RELEASE_SECONDS)
    return _search(index, name, pin, python, target, ranks)


def find_in_index(
    index: bytes, query: str, *, python: str | None = None, target: str | None = None
) -> Compatibility:
    """Perform the same search offline from a Simple API JSON project document."""
    name, pin = parse_query(query)
    python, ranks = _runtime(python, target)
    return _search(index, name, pin, python, target, ranks)


@lru_cache(maxsize=2)
def _matrix(targets: tuple[tuple[str, str], ...]) -> tuple[dict[Tag, int], dict[str, int]]:
    """Index explicit targets once, even across a batch of many projects."""
    by_tag: dict[Tag, int] = {}
    by_python: dict[str, int] = {}
    for position, (python, target) in enumerate(targets):
        python, ranks = _runtime(python, target)
        bit = 1 << position
        by_python[python] = by_python.get(python, 0) | bit
        for tag in ranks:
            by_tag[tag] = by_tag.get(tag, 0) | bit
    return by_tag, by_python


def catalog(index: bytes, name: str, *, targets: list[tuple[str, str]]) -> list[tuple[str, int]]:
    """Return public stable versions and wheel masks for (Python, target) pairs.

    Bit i is set if at least one non-yanked wheel matches targets[i]. As for
    replacement suggestions, omit releases with unusable tags or constraints.
    """
    name = pypi._project_name(name)
    by_tag, by_python = _matrix(tuple(targets))
    releases = _releases(index, name)
    constraints: dict[SpecifierSet, int] = {}
    result = []
    for version in _stable(releases):
        mask = 0
        try:
            for _, wheel_tags, spec in _wheels(releases[version], name, version):
                compatible = 0
                for tag in wheel_tags:
                    compatible |= by_tag.get(tag, 0)
                if compatible and spec is not None:
                    if spec not in constraints:
                        constraints[spec] = sum(
                            bits
                            for python, bits in by_python.items()
                            if spec.contains(python, prereleases=True)
                        )
                    compatible &= constraints[spec]
                mask |= compatible
        except InputError:
            continue
        result.append((str(version), mask))
    return result
