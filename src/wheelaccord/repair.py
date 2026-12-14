"""Suggest shared platform markers, optionally editing a new copy of pyproject.toml."""

from __future__ import annotations

import re
import stat
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from packaging.version import Version

from .compare import Group, Report
from .copies import save_copy
from .metadata import Declarations, parse_declarations
from .model import InputError, parse_filename

_MAX_PROJECT_BYTES = 2 * 1024 * 1024
_LINUX = re.compile(
    r"(?:linux|manylinux(?:1|2010|2014)|(?:manylinux|musllinux)_[0-9]+_[0-9]+)"
    r"_(x86_64|aarch64|i686|armv7l|ppc64le|s390x|riscv64)"
)
_MAC = re.compile(r"macosx_[0-9]+_[0-9]+_(x86_64|arm64|universal2)")
_WINDOWS = {"win32": "i686", "win_amd64": "x86_64", "win_arm64": "aarch64"}


def _platform(tag: str) -> tuple[str, tuple[str, ...]]:
    if tag in _WINDOWS:
        return "win32", (_WINDOWS[tag],)
    if match := _LINUX.fullmatch(tag):
        return "linux", (match[1],)
    if match := _MAC.fullmatch(tag):
        if match[1] == "universal2":
            return "darwin", ("aarch64", "x86_64")
        return "darwin", ("aarch64" if match[1] == "arm64" else "x86_64",)
    raise InputError(f"Cannot infer one supported OS from platform tag {tag!r}")


def _supported_abi(python: str, abi: str) -> bool:
    if re.fullmatch(r"py3[0-9]{0,2}", python):
        return abi == "none"
    if not re.fullmatch(r"cp3[0-9]{1,2}", python):
        return False
    return abi in {"none", "abi3", "abi3t"} or bool(re.fullmatch(python + "(?:m|d|dm|t|td)?", abi))


def _systems(report: Report) -> dict[str, Group]:
    """Find a common target so a CPU or Python change cannot explain the entire split."""
    systems: dict[str, Group] = {}
    targets: dict[str, set[tuple[str, str, str]]] = {}
    for group in report.groups:
        for wheel in group.wheels:
            os_names = set()
            for tag in sorted(parse_filename(wheel.filename)[2], key=str):
                python, abi = tag.interpreter, tag.abi
                if not _supported_abi(python, abi):
                    raise InputError(f"Unsupported Python or ABI tag: {python}-{abi}")
                system, machines = _platform(tag.platform)
                os_names.add(system)
                if len(os_names) != 1:
                    raise InputError(f"Wheel spans multiple operating systems: {wheel.filename}")
                if systems.setdefault(system, group) is not group:
                    raise InputError(
                        f"Wheels for {system} disagree. OS markers cannot separate them."
                    )
                for machine in machines:
                    targets.setdefault(system, set()).add((python, abi, machine))
    if not set.intersection(*targets.values()):
        raise InputError("Need a shared Python, ABI and CPU architecture across all observed OSes")
    return systems


@dataclass(frozen=True)
class _Rule:
    dependency: str
    platforms: tuple[str, ...]  # Empty for a dependency shared by every observed OS.

    def render(self, original: str | None = None, quote: str = '"') -> str:
        value = self.dependency if original is None else original
        if not self.platforms:
            return value
        inner = "'" if quote == '"' else '"'
        condition = " or ".join(
            f"sys_platform == {inner}{os_name}{inner}" for os_name in self.platforms
        )
        return f"{value}; {condition}"


def _plan(report: Report, systems: dict[str, Group]) -> dict[str, _Rule]:
    names: dict[str, str] = {}
    present: dict[str, set[str]] = {}
    for system, group in systems.items():
        for text in group.requires_dist:
            # Reports retain a digest for direct references, never the URL.
            # Skip repr parsing of marker literals we cannot safely reconstruct.
            if " @ " in text:
                raise InputError("Cannot reconstruct direct URL dependencies")
            if ";" in text:
                raise InputError("Existing markers need manual review before adding OS conditions")
            if "===" in text:
                raise InputError("Arbitrary equality (===) needs manual review")
            name = canonicalize_name(Requirement(text).name)
            if name == report.project:
                raise InputError("Cannot rewrite a dependency on the project itself")
            if names.setdefault(name, text) != text:
                raise InputError(f"Conflicting version constraints or requested extras for {name}")
            present.setdefault(name, set()).add(system)
    return {
        name: _Rule(text, () if present[name] == systems.keys() else tuple(sorted(present[name])))
        for name, text in sorted(names.items())
    }


def _declarations(report: Report, dependencies: list[str], python: str | None) -> Declarations:
    # Use the same normalization and input limits as a rebuilt wheel. An
    # otherwise valid union can exceed the metadata budget after adding markers.
    fields = ["Metadata-Version: 2.4", f"Name: {report.project}", f"Version: {report.version}"]
    if python is not None:
        fields.append(f"Requires-Python: {python}")
    fields.extend(f"Requires-Dist: {value}" for value in dependencies)
    data = ("\n".join(fields) + "\n\n").encode("utf-8")
    return parse_declarations(data, report.project, Version(report.version))


def _toml(text: str) -> dict[str, Any]:
    if sys.version_info >= (3, 11):
        import tomllib

        try:
            return tomllib.loads(text)
        except (ValueError, RecursionError, OverflowError):
            raise InputError("Invalid TOML in project file") from None
    raise InputError("Writing a project copy requires Python 3.11 or later")


def _check_project(project: dict[str, Any], report: Report) -> list[str]:
    dynamic = project.get("dynamic", [])
    if not isinstance(dynamic, list) or not all(isinstance(value, str) for value in dynamic):
        raise InputError("Expected project.dynamic to be a list of field names")
    if set(dynamic) & {
        "name",
        "version",
        "dependencies",
        "optional-dependencies",
        "requires-python",
    }:
        raise InputError("Cannot edit dynamic project identity, dependencies or Python support")
    if project.get("optional-dependencies", {}) != {}:
        raise InputError("Project optional dependencies need manual review")

    name = project.get("name")
    version = project.get("version")
    try:
        if not isinstance(name, str) or not isinstance(version, str):
            raise ValueError
        identity = canonicalize_name(name, validate=True), Version(version)
        if identity != (report.project, Version(report.version)):
            raise ValueError
    except ValueError:
        raise InputError(
            f"Expected a static project name and version matching {report.project}=={report.version}"
        ) from None

    dependencies = project.get("dependencies")
    if not isinstance(dependencies, list) or not all(
        isinstance(value, str) and value.isprintable() for value in dependencies
    ):
        raise InputError("Expected a static project.dependencies array of plain strings")
    python = project.get("requires-python")
    if python is not None and (not isinstance(python, str) or not python.isprintable()):
        raise InputError("Expected a plain string for project.requires-python")
    # Reject impossible list lengths before allocating a metadata header per
    # element. A small TOML file can hold hundreds of thousands of short strings.
    mismatch = "project.dependencies must match one wheel group without duplicates"
    if all(len(dependencies) != len(group.requires_dist) for group in report.groups):
        raise InputError(mismatch)
    parsed = _declarations(report, dependencies, python)
    if parsed.requires_python != report.groups[0].requires_python:
        raise InputError("project.requires-python does not match the wheels")
    normalized = tuple(map(str, parsed.requires_dist))
    if len(dependencies) != len(normalized) or not any(
        normalized == group.requires_dist for group in report.groups
    ):
        raise InputError(mismatch)
    return dependencies


_HEADER = re.compile(r"(?m)^[ \t]*\[[ \t]*project[ \t]*\][ \t]*(?:#[^\r\n]*)?\r?$")
_START = re.compile(r"(?m)^([ \t]*)dependencies[ \t]*=[ \t]*\[")
_ENTRY = re.compile(r"""([ \t\r\n]*)(["'])([^"'\\\r\n]*)\2([ \t]*,)?""")
_END = re.compile(r"[ \t\r\n]*\]")
_LAYOUT_ERROR = (
    "Expected a [project] table and a plain dependencies = [...] array without "
    "internal comments, escapes or multiline strings. Apply the dry run manually."
)


def _patch(text: str, report: Report, rules: dict[str, _Rule]) -> str:
    document = _toml(text)
    project = document.get("project")
    if not isinstance(project, dict):
        raise InputError("Expected a [project] table")
    original = _check_project(project, report)
    header = _HEADER.search(text)
    start = _START.search(text, header.end()) if header else None
    if not start:
        raise InputError(_LAYOUT_ERROR)

    # Locate only plain string literals already verified by tomllib. Preserve
    # existing spelling, order, quotes, whitespace, commas and line endings.
    cursor = start.end()
    parts = [text[:cursor]]
    pending = rules.copy()
    expected = []
    quote, separator, comma = '"', " ", ""
    for value in original:
        entry = _ENTRY.match(text, cursor)
        if not entry or entry[3] != value:
            raise InputError(_LAYOUT_ERROR)
        prefix, quote, _, comma = entry.groups("")
        if "\n" in prefix:
            newline = "\r\n" if "\r\n" in prefix else "\n"
            separator = newline + prefix.rpartition("\n")[2]
        rule = pending.pop(canonicalize_name(Requirement(value).name))
        marked = rule.render(value, quote)
        expected.append(marked)
        parts.append(f"{prefix}{quote}{marked}{quote}{comma}")
        cursor = entry.end()
    end = _END.match(text, cursor)
    if not end:
        raise InputError(_LAYOUT_ERROR)
    if not original and "\n" in end[0]:
        separator = ("\r\n" if "\r\n" in end[0] else "\n") + start[1] + "    "
        comma = ","
    if pending:
        if len(separator) * len(pending) > _MAX_PROJECT_BYTES:
            raise InputError("Indentation would make the copy exceed 2 MiB")
        if original and not comma:
            parts.append(",")
        if original or comma:
            parts.append(separator)
        added = [rule.render(quote=quote) for rule in pending.values()]
        parts.append(("," + separator).join(f"{quote}{value}{quote}" for value in added))
        if comma:
            parts.append(",")
        expected.extend(added)
    parts.append(text[cursor:])
    candidate = "".join(parts)
    # A table header in a multiline string can fool a textual search.
    # Require the full parsed document to differ exactly where intended.
    if _toml(candidate) != {**document, "project": {**project, "dependencies": expected}}:
        raise InputError(_LAYOUT_ERROR)
    _declarations(report, expected, project.get("requires-python"))
    return candidate


def _copy(project: Path, output: Path, report: Report, rules: dict[str, _Rule]) -> None:
    if not stat.S_ISREG(project.lstat().st_mode):
        raise InputError("Expected a regular pyproject.toml file, not a symlink or directory")
    with project.open("rb") as stream:
        data = stream.read(_MAX_PROJECT_BYTES + 1)
    if len(data) > _MAX_PROJECT_BYTES:
        raise InputError("Project file exceeds 2 MiB")
    try:
        source = data.decode("utf-8")
    except UnicodeDecodeError:
        raise InputError("Expected a UTF-8 project file") from None
    patched = _patch(source, report, rules).encode("utf-8")
    if len(patched) > _MAX_PROJECT_BYTES:
        raise InputError("New project copy would exceed 2 MiB")
    save_copy(output, patched)


def repair(report: Report, *, project: Path | None = None, output: Path | None = None) -> str:
    """Return a reviewable PEP 621 proposal. A project and output opt in to writing a copy."""
    if (project is None) != (output is None):
        raise InputError("Use --project and --output together, or omit both for a dry run")
    if report.source != "local" or report.status != "differ":
        raise InputError("Expected differing local wheels. Run wheelaccord check first.")
    if any(group.provides_extra for group in report.groups):
        raise InputError("Provides-Extra declarations need manual review")
    python = report.groups[0].requires_python
    if any(group.requires_python != python for group in report.groups):
        raise InputError("Requires-Python differs between wheels")
    systems = _systems(report)
    rules = _plan(report, systems)
    dependencies = [rule.render() for rule in rules.values()]
    _declarations(report, dependencies, python)
    lines = [
        f"# Proposed dependencies for {report.project}=={report.version}",
        f"# Assumes only the OS explains the differences. Observed: {', '.join(sorted(systems))}.",
        "# Check unobserved platforms and remove build-time OS branching.",
        "# Rebuild every wheel, run wheelaccord check on the new set and test each target.",
    ]
    if project is not None and output is not None:
        _copy(project, output, report, rules)
        lines.append(f"# Wrote a new project copy to {str(output)!r}. Review it before use.")
    else:
        lines.append("# Dry run. Replace only the dependencies field in [project].")
    lines.extend(["[project]", "dependencies = ["])
    lines.extend(f'    "{value}",' for value in dependencies)
    lines.append("]")
    return "\n".join(lines) + "\n"
