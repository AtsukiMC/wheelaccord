"""Group wheels by declaration set and explain exactly which groups differ."""

from __future__ import annotations

import hashlib
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Literal

from .metadata import Declarations, parse_declarations
from .model import MAX_WHEELS, Artifact, InputError, parse_filename
from .probes import Example, find_example


@dataclass(frozen=True)
class Wheel:
    filename: str
    metadata_sha256: str
    metadata_url: str | None


@dataclass(frozen=True)
class Group:
    id: str
    wheels: tuple[Wheel, ...]
    requires_python: str | None
    provides_extra: tuple[str, ...]
    requires_dist: tuple[str, ...]


@dataclass(frozen=True)
class Difference:
    field: str
    value: str
    groups: tuple[str, ...]


@dataclass(frozen=True)
class Report:
    project: str
    version: str
    source: Literal["pypi", "local"]
    status: Literal["agree", "differ"]
    wheel_count: int
    groups: tuple[Group, ...]
    differences: tuple[Difference, ...]
    examples: tuple[Example, ...]
    schema_version: int = 1


def _differences(groups: list[Group]) -> Iterator[Difference]:
    entries: dict[tuple[str, str], list[str]] = defaultdict(list)
    for group in groups:
        if group.requires_python:
            entries["Requires-Python", group.requires_python].append(group.id)
        for extra in group.provides_extra:
            entries["Provides-Extra", extra].append(group.id)
        for requirement in group.requires_dist:
            entries["Requires-Dist", requirement].append(group.id)
    for (field, value), ids in sorted(entries.items()):
        if len(ids) != len(groups):
            yield Difference(field, value, tuple(ids))


def _examples(groups: list[Group], rules: list[Declarations]) -> Iterator[Example]:
    if len(groups) < 2:
        return
    # Give each of the largest groups a turn as the target. No group is
    # authoritative and no example affects the result of the check.
    for index, group in enumerate(groups[:8]):
        other = 1 if index == 0 else 0
        example = find_example(
            tuple(wheel.filename for wheel in group.wheels),
            group.id,
            rules[index],
            groups[other].id,
            rules[other],
        )
        if example:
            yield example


def compare(artifacts: Iterable[Artifact]) -> Report:
    """Compare at least two distinct wheels of one release, in any input order."""
    inputs: dict[str, Artifact] = {}
    for artifact in artifacts:
        if artifact.filename in inputs:
            raise InputError(f"Duplicate wheel filename: {artifact.filename!r}")
        if len(inputs) >= MAX_WHEELS:
            raise InputError(f"At most {MAX_WHEELS} wheels can be compared")
        inputs[artifact.filename] = artifact
    if not inputs:
        raise InputError("Need at least two distinct wheels of the same release to compare")

    name, version, _ = parse_filename(min(inputs))
    if len(inputs) == 1:
        raise InputError(
            f"Need at least two distinct wheels of {name}=={version} to compare, found only one"
        )
    remote = inputs[min(inputs)].url is not None
    by_digest: dict[str, Declarations] = {}
    grouped: dict[Declarations, list[Wheel]] = defaultdict(list)
    for filename, artifact in sorted(inputs.items()):
        if parse_filename(filename)[:2] != (name, version):
            raise InputError(f"Expected only wheels of {name}=={version}, got {filename}")
        if (artifact.url is not None) != remote:
            raise InputError("Cannot mix local and PyPI wheels")
        digest = hashlib.sha256(artifact.metadata).hexdigest()
        if digest not in by_digest:
            try:
                by_digest[digest] = parse_declarations(artifact.metadata, name, version)
            except InputError as exc:
                raise InputError(f"{filename}: {exc}") from exc
        url = artifact.url + ".metadata" if artifact.url else None
        grouped[by_digest[digest]].append(Wheel(filename, digest, url))

    # Prefer a concise majority comparison; break ties by the first filename.
    rules = sorted(grouped, key=lambda r: (-len(grouped[r]), grouped[r][0].filename))
    groups = [
        Group(
            f"G{index}",
            tuple(grouped[rule]),
            rule.requires_python,
            rule.provides_extra,
            tuple(map(str, rule.requires_dist)),
        )
        for index, rule in enumerate(rules, start=1)
    ]
    return Report(
        name,
        str(version),
        "pypi" if remote else "local",
        "agree" if len(groups) == 1 else "differ",
        len(inputs),
        tuple(groups),
        tuple(_differences(groups)),
        tuple(_examples(groups, rules)),
    )
