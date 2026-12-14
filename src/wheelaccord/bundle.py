"""Make an offline wheel finder from public PyPI or a local index snapshot."""

from __future__ import annotations

import hashlib
import stat
from collections.abc import Iterable, Iterator
from datetime import date, datetime, timezone
from pathlib import Path
from time import monotonic
from typing import Any

from . import pypi
from .compat import TARGETS, catalog, parse_query
from .copies import save_copy
from .model import InputError
from .render import standalone_html

PYTHONS = tuple(f"3.{minor}" for minor in range(8, 16))
MAX_BYTES = 32 * 1024 * 1024


def _local(directory: Path) -> Iterator[tuple[str, bytes]]:
    for path in sorted(directory.glob("*.json")):
        if not stat.S_ISREG(path.lstat().st_mode):
            raise InputError(f"Expected a regular file: {path.name!r}")
        name = pypi._project_name(path.stem)
        with path.open("rb") as source:
            data = source.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise InputError(f"Index too large: {name}")
        yield name, data


def _snapshot(
    sources: Iterable[tuple[str, bytes]], as_of: date, selection: tuple[str, ...] = ()
) -> dict[str, Any]:
    """Encode ordered stable releases as a 48-bit mask per release."""
    profiles = [(python, target) for target in TARGETS for python in PYTHONS]
    if len(profiles) > 53:
        raise InputError("Too many profiles for exact JavaScript integer arithmetic")
    projects: dict[str, list[tuple[str, int]]] = {}
    digest = hashlib.sha256()
    for name, data in sources:
        if name in projects:
            raise InputError(f"Duplicate project: {name}")
        digest.update(hashlib.sha256(data).digest())
        projects[name] = catalog(data, name, targets=profiles)
    if not any(projects.values()):
        raise InputError("No stable releases found in the supplied indexes")
    return {
        "date": as_of.isoformat(),
        "sourceDigest": digest.hexdigest(),
        "pythons": PYTHONS,
        "targets": TARGETS,
        "projects": projects,
        "selection": selection,
    }


def snapshot(directory: Path, as_of: date) -> dict[str, Any]:
    """Read a directory of PROJECT.json files without contacting PyPI."""
    return _snapshot(_local(directory), as_of)


def _public(queries: list[str]) -> dict[str, Any]:
    if not 1 <= len(queries) <= 25:
        raise InputError("Select 1 to 25 public projects with --fetch")
    # Validate every argument up front. Only names go to PyPI. Both the
    # selected pins and the wheel availability table go into the HTML.
    selected: dict[str, str] = {}
    for query in queries:
        name, version = parse_query(query)
        if name in selected:
            raise InputError(f"Duplicate project: {name}")
        if version and (version.is_prerelease or version.local is not None):
            raise InputError("Use stable public versions for a bundle")
        selected[name] = name if version is None else f"{name}=={version}"
        if len(selected[name]) > 512:
            raise InputError("Normalized requirement exceeds 512 characters")
    deadline = monotonic() + pypi._RELEASE_SECONDS
    sources = ((name, pypi._index(name, deadline)) for name in sorted(selected))
    return _snapshot(sources, datetime.now(timezone.utc).date(), tuple(selected.values()))


def build(output: Path, queries: list[str], *, directory: Path | None, as_of: date | None) -> str:
    """Build either a live public project selection or an offline directory."""
    if directory is None:
        if as_of is not None:
            raise InputError("Use --as-of only with --index")
        data = _public(queries)
    else:
        if queries or as_of is None:
            raise InputError("Use --index DIR with --as-of YYYY-MM-DD and no project arguments")
        data = snapshot(directory, as_of)
    save_copy(output, standalone_html(data, finder=True).encode("utf-8"))
    rows = data["projects"].values()
    return (
        f"Wrote {str(output)!r} with {sum(map(bool, rows))} projects and "
        f"{sum(map(len, rows))} stable releases. Snapshot date: {data['date']}.\n"
    )
