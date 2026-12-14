"""Review exact requirement pins and prepare an explicitly approved copy."""

from __future__ import annotations

import json
import re
import stat
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from pathlib import Path

from packaging.utils import canonicalize_name
from packaging.version import Version

from .compat import Compatibility, find, validate_target
from .copies import save_copy
from .model import InputError
from .pypi import parse_pin

_LIMIT = 1024 * 1024
_MAX_PROJECTS = 25
_NAME = r"[a-zA-Z0-9._-]+"
_LINE = re.compile(
    rf"[ \t]*(?P<name>{_NAME})(?:\[(?P<extras>{_NAME}(?:[ \t]*,[ \t]*{_NAME})*)\])?"
    r"[ \t]*==[ \t]*(?P<version>[a-zA-Z0-9.!_-]+)[ \t]*(?:[ \t]#.*)?"
)
# Python's splitlines() recognizes several non-ASCII separators as well.
# Refuse ambiguous files instead of validating different logical lines from pip.
_UNSAFE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\x85\u2028\u2029]|\r(?!\n)")


@dataclass(frozen=True)
class _Pin:
    name: str
    version: Version
    start: int
    end: int

    @property
    def query(self) -> str:
        return f"{self.name}=={self.version}"


def _read(path: Path) -> str:
    if not stat.S_ISREG(path.lstat().st_mode):
        raise InputError("Expected a regular requirements file")
    with path.open("rb") as source:
        data = source.read(_LIMIT + 1)
    if len(data) > _LIMIT:
        raise InputError("Requirements file exceeds 1 MiB")
    try:
        text = data.decode("utf-8")
    except UnicodeError:
        raise InputError("Expected UTF-8 requirements") from None
    if _UNSAFE.search(text):
        raise InputError("Unsupported control character or line ending in requirements")
    return text


def _stable(query: str) -> tuple[str, Version]:
    name, version = parse_pin(query)
    if len(f"{name}=={version}") > 512:
        raise InputError("Normalized requirement exceeds 512 characters")
    if version.local is not None or version.is_prerelease:
        raise InputError("Expected a public stable pin")
    return name, version


def _parse(text: str) -> dict[str, _Pin]:
    pins: dict[str, _Pin] = {}
    offset = int(text.startswith("\ufeff"))
    for number, raw in enumerate(text[offset:].splitlines(keepends=True), 1):
        start = offset
        offset += len(raw)
        line = raw.rstrip("\r\n")
        if number <= 2 and re.match(r"^[ \t]*#.*coding[:=]", line):
            raise InputError("Remove encoding directives and save the file as UTF-8")
        if line.rstrip().endswith("\\"):
            raise InputError(f"Line continuations are not supported (line {number})")
        if not line.strip(" \t") or line.lstrip(" \t").startswith("#"):
            continue
        # Never include the original line, which may contain a private URL.
        message = f"Expected a stable NAME==VERSION pin at line {number}"
        match = _LINE.fullmatch(line)
        if match is None:
            raise InputError(message)
        try:
            name, version = _stable(f"{match['name']}=={match['version']}")
            if match["extras"]:
                for extra in match["extras"].split(","):
                    canonicalize_name(extra.strip(), validate=True)
        except (ValueError, InputError):
            raise InputError(message) from None
        if name in pins:
            raise InputError(f"Duplicate project at line {number}")
        pins[name] = _Pin(
            name, version, start + match.start("version"), start + match.end("version")
        )
    if not pins:
        raise InputError("No exact requirements found")
    return pins


def _selection(pins: dict[str, _Pin], only: Iterable[str]) -> list[_Pin]:
    try:
        names = {canonicalize_name(item, validate=True) for item in only}
    except ValueError:
        raise InputError("Expected a project name for --only") from None
    if names - pins.keys():
        raise InputError("A project selected with --only does not appear in this file")
    return [pin for pin in pins.values() if not names or pin.name in names]


def _approvals(
    selected: list[_Pin], accepted: list[str], output: Path | None, fetch: bool
) -> dict[str, Version]:
    if (output is not None or accepted) and not (fetch and output is not None and accepted):
        raise InputError("Writing a copy requires --fetch, --accept NAME==VERSION and -o FILE")
    result: dict[str, Version] = {}
    names = {pin.name for pin in selected}
    for item in accepted:
        name, version = _stable(item)
        if name in result or name not in names:
            raise InputError("Each --accept must name a different selected project")
        result[name] = version
    return result


def _write_copy(
    path: Path,
    text: str,
    checks: list[Compatibility],
    pins: dict[str, _Pin],
    approved: dict[str, Version],
) -> None:
    updates: dict[str, Version] = {}
    for check in checks:
        if check.status == "match":
            continue
        if check.replacement is None:
            raise InputError(f"No matching alternative for {check.requested}. No copy written.")
        name, version = _stable(check.replacement)
        updates[name] = version
    if approved != updates:
        raise InputError(
            "Approvals differ from current proposals. Review --fetch without -o again."
        )
    # Only replace the exact version spans. Keep comments, extras, BOM and
    # line breaks, including files with no final newline, byte for byte.
    parts: list[str] = []
    offset = 0
    for name, pin in pins.items():
        if name in updates:
            parts.extend([text[offset : pin.start], str(updates[name])])
            offset = pin.end
    parts.append(text[offset:])
    save_copy(path, "".join(parts).encode("utf-8"))


def _summary(check: Compatibility) -> str:
    line = f"{check.requested}  {check.status}"
    if check.replacement and check.pin:
        _, old = parse_pin(check.pin)
        _, new = parse_pin(check.replacement)
        line += f"  ->  {check.replacement}"
        if (old.epoch, old.major) != (new.epoch, new.major):
            line += "  [major or epoch change]"
        if new < old:
            line += "  [downgrade]"
    return line


def review_pins(
    path: Path,
    *,
    only: list[str],
    fetch: bool,
    python: str | None,
    target: str | None,
    accepted: list[str],
    output: Path | None,
    as_json: bool,
) -> tuple[str, int]:
    """Validate the entire file and scope before any PyPI request."""
    text = _read(path)
    pins = _parse(text)
    selected = _selection(pins, only)
    validate_target(python=python, target=target)
    approved = _approvals(selected, accepted, output, fetch)
    if fetch and len(selected) > _MAX_PROJECTS:
        raise InputError("Select at most 25 projects per fetch with --only")
    checks = [find(pin.query, python=python, target=target) for pin in selected] if fetch else []
    if output is not None:
        _write_copy(output, text, checks, pins, approved)
    skipped = len(pins) - len(selected)
    queries = [pin.query for pin in selected]
    status = int(output is None and any(check.status != "match" for check in checks))
    if as_json:
        data = {
            "schema_version": 1,
            "selected": queries,
            "skipped": skipped,
            "checks": [asdict(check) for check in checks] if fetch else None,
            "copy_written": output is not None,
        }
        return json.dumps(data, indent=2) + "\n", status
    lines = [f"{len(selected)} selected, {skipped} unchecked"]
    if not fetch:
        lines.extend(["Offline preview. --fetch sends these project names to PyPI:", *queries])
    else:
        lines.append(f"Python {checks[0].python}  /  {checks[0].target}")
        lines.extend(map(_summary, checks))
        if output is not None:
            lines.append("Wrote a review copy. The original file is unchanged.")
        elif any(check.status != "match" and not check.replacement for check in checks):
            lines.append(
                "Some pins have no matching alternative. Review them or narrow with --only."
            )
        elif status:
            lines.append(
                "To write a copy, pass --accept NAME==VERSION for each proposal and -o FILE."
            )
        lines.append("Wheel availability only. Review upgrades, resolve dependencies and test.")
    return "\n".join(lines) + "\n", status
