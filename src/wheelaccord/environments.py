"""Deterministic CPython marker examples inspired by common wheel tags."""

from __future__ import annotations

import re
from collections.abc import Iterator

from packaging.tags import Tag

from .model import parse_filename


def environment(python: str, system: str, machine: str) -> dict[str, str]:
    """Provide every marker key so that the host platform cannot affect results."""
    platform, release = {
        "linux": ("Linux", "6.8.0"),
        "darwin": ("Darwin", "24.0.0"),
        "win32": ("Windows", "11"),
    }[system]
    return {
        "implementation_name": "cpython",
        "implementation_version": python + ".0",
        "os_name": "nt" if system == "win32" else "posix",
        "platform_machine": machine,
        "platform_release": release,
        "platform_system": platform,
        "platform_version": release,
        "python_full_version": python + ".0",
        "platform_python_implementation": "CPython",
        "python_version": python,
        "sys_platform": system,
        "extra": "",
    }


def _platforms(tag: str) -> Iterator[tuple[str, str]]:
    if tag == "any":
        yield "linux", "x86_64"
        yield "win32", "AMD64"
        yield "darwin", "arm64"
    elif tag.startswith(("manylinux", "musllinux", "linux_")):
        for arch in ("x86_64", "aarch64", "i686", "s390x", "ppc64le", "armv7l", "riscv64"):
            if tag.endswith("_" + arch):
                yield "linux", arch
    elif tag.startswith("macosx_"):
        if tag.endswith(("_arm64", "_universal2")):
            yield "darwin", "arm64"
        if tag.endswith(("_x86_64", "_universal2")):
            yield "darwin", "x86_64"
    else:
        machine = {"win32": "x86", "win_amd64": "AMD64", "win_arm64": "ARM64"}.get(tag)
        if machine:
            yield "win32", machine


def _versions(tag: Tag) -> Iterator[str]:
    if tag.interpreter == "py2":
        yield "2.7"
        return
    if tag.interpreter == "py3":
        yield "3.12"
        floor = 8
    else:
        match = re.fullmatch(r"(cp|py)([23])([0-9]{1,2})", tag.interpreter)
        if not match:
            return
        minor = int(match[3])
        yield f"{match[2]}.{minor}"
        if match[2] != "3" or (match[1] == "cp" and tag.abi not in {"abi3", "abi3t"}):
            return
        floor = minor + 1
    for candidate in range(floor, 16):
        if candidate != 12 or tag.interpreter != "py3":
            yield f"3.{candidate}"


def samples(filenames: tuple[str, ...]) -> Iterator[tuple[str, dict[str, str]]]:
    seen = set()
    for filename in filenames:
        for tag in sorted(parse_filename(filename)[2], key=str):
            for python in _versions(tag):
                for system, machine in _platforms(tag.platform):
                    key = python, system, machine
                    if key not in seen:
                        seen.add(key)
                        yield filename, environment(*key)
