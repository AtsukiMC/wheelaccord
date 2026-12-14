"""Parse only the Core Metadata fields used to compare dependency declarations."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from email import policy
from email.parser import Parser

from packaging.markers import Marker, UndefinedComparison, UndefinedEnvironmentName
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.utils import canonicalize_name, canonicalize_version
from packaging.version import Version

from .environments import environment
from .model import MAX_METADATA_BYTES, InputError

# Bound work independently of the (often much longer) project description.
_MAX_FIELDS = 2048
_MAX_FIELD_LENGTH = 8192


@dataclass(frozen=True)
class Dependency:
    """A normalized requirement with its condition kept separate for evaluation."""

    requirement: str
    marker: Marker | None

    def __str__(self) -> str:
        if self.marker is None:
            return self.requirement
        # packaging renders decoded literal backslashes verbatim. Keep a
        # literal "\n" distinct from a newline when the result is read again.
        marker = str(self.marker).replace("\\", "\\\\")
        separator = " ; " if " @ " in self.requirement else "; "
        return self.requirement + separator + marker


@dataclass(frozen=True)
class Declarations:
    requires_python: str | None
    provides_extra: tuple[str, ...]
    requires_dist: tuple[Dependency, ...]


def _specifiers(spec: SpecifierSet) -> str:
    """Normalize spelling without changing compatible or prefix match precision."""
    values = set()
    for item in spec:
        version = item.version
        if item.operator == "===":
            # Arbitrary equality ignores case but preserves the version text,
            # including leading and trailing zeros. 26.3 accepts an empty one.
            if not version:
                raise ValueError("Empty arbitrary equality version")
            version = version.lower()
        elif item.operator in ("==", "!=") and version.endswith(".*"):
            version = canonicalize_version(version[:-2], strip_trailing_zero=False) + ".*"
        else:
            version = canonicalize_version(version, strip_trailing_zero=item.operator != "~=")
        values.add(item.operator + version)
    return ",".join(sorted(values))


def _name(value: str) -> str:
    return canonicalize_name(value, validate=True)


def _check_marker_operands(marker: Marker) -> None:
    # packaging can treat a variable on the right as a literal when both
    # operands are variables. Check its normalized spelling, where a quoted
    # value never contains its delimiter, without accessing private parser nodes.
    operands = [
        token
        for token in re.findall(r"""'[^']*'|"[^"]*"|\w+""", str(marker))
        if token not in {"and", "or", "in", "not"}
    ]
    for left, right in zip(operands[::2], operands[1::2], strict=True):
        if (left[0] in "'\"") == (right[0] in "'\""):
            raise ValueError("Expected one variable and one literal in each comparison")
        if {"extras", "dependency_groups"}.intersection((left, right)):
            raise ValueError("Lock-only marker in Core Metadata")


def _dependency(value: str) -> Dependency:
    req = Requirement(value)
    label = _name(req.name)
    if req.extras:
        label += "[" + ",".join(sorted({_name(e) for e in req.extras})) + "]"
    if req.url is not None:
        # Direct references may contain credentials or paths. Compare identities
        # without embedding the URL in console output, HTML or shared reports.
        label += " @ sha256:" + hashlib.sha256(req.url.encode("utf-8")).hexdigest()
    else:
        label += _specifiers(req.specifier)
    return Dependency(label, req.marker)


def _headers(data: bytes) -> dict[str, list[str]]:
    if not data or len(data) > MAX_METADATA_BYTES:
        raise InputError("Empty or oversized METADATA")
    try:
        message = Parser(policy=policy.compat32).parsestr(data.decode("utf-8"), headersonly=True)
    except UnicodeDecodeError as exc:
        raise InputError("METADATA must be UTF-8") from exc
    if message.defects:
        raise InputError("Malformed METADATA header block")
    fields: dict[str, list[str]] = {}
    for key, raw in message.raw_items():
        key = key.lower()
        if key not in {
            "metadata-version",
            "name",
            "version",
            "requires-python",
            "provides-extra",
            "requires-dist",
            "requires",
        }:
            continue
        value = re.sub(r"\r?\n(?=[ \t])", "", raw).strip(" \t")
        if (
            not value
            or len(value) > _MAX_FIELD_LENGTH
            or not value.replace("\t", " ").isprintable()
        ):
            raise InputError(f"Empty, non-printable or oversized {key} header")
        fields.setdefault(key, []).append(value)
    if sum(map(len, fields.values())) > _MAX_FIELDS:
        raise InputError("Too many dependency metadata fields")
    if "requires" in fields:
        raise InputError("Legacy Requires is unsupported; expected Requires-Dist")
    for key in ("metadata-version", "name", "version", "requires-python"):
        if len(fields.get(key, [])) > 1:
            raise InputError(f"Duplicate {key} header")
        if key != "requires-python" and key not in fields:
            raise InputError(f"Missing {key} header")
    return fields


def parse_declarations(data: bytes, name: str, version: Version) -> Declarations:
    """Read a single wheel, checking its declared identity against the filename."""
    fields = _headers(data)
    if fields["metadata-version"][0] not in {"1.2", "2.1", "2.2", "2.3", "2.4", "2.5"}:
        raise InputError("Unsupported Metadata-Version (expected 1.2 or 2.1 through 2.5)")
    try:
        identity = _name(fields["name"][0]), Version(fields["version"][0])
    except ValueError as exc:
        raise InputError("Invalid Name or Version in METADATA") from exc
    if identity != (name, version):
        raise InputError("METADATA Name or Version does not match the wheel filename")

    try:
        python = None
        if "requires-python" in fields:
            value = fields["requires-python"][0]
            # SpecifierSet discards empty clauses anywhere. Only a trailing
            # comma is allowed by the dependency specifier grammar.
            if not all(part.strip() for part in value.removesuffix(",").split(",")):
                raise ValueError("Empty version clause")
            python = _specifiers(SpecifierSet(value))
    except ValueError as exc:
        raise InputError("Invalid Requires-Python") from exc
    try:
        extras = tuple(sorted({_name(x) for x in fields.get("provides-extra", [])}))
    except ValueError as exc:
        raise InputError("Invalid Provides-Extra") from exc

    dependencies: set[Dependency] = set()
    for index, raw in enumerate(fields.get("requires-dist", []), start=1):
        try:
            dep = _dependency(raw)
            if not str(dep).isprintable():
                raise ValueError
            if dep.marker is not None:
                # Validate the Core Metadata context, including for identical
                # wheels where no example will be needed.
                _check_marker_operands(dep.marker)
                dep.marker.evaluate(
                    environment=environment("3.12", "linux", "x86_64"), context="metadata"
                )
            dependencies.add(dep)
        except (ValueError, RecursionError, UndefinedComparison, UndefinedEnvironmentName) as exc:
            raise InputError(f"Invalid Requires-Dist header #{index}") from exc
    return Declarations(python, extras, tuple(sorted(dependencies, key=str)))
