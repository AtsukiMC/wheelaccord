"""Shared inputs for the two ways to read a wheel's Core Metadata."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from packaging.tags import Tag
from packaging.utils import canonicalize_name, parse_wheel_filename
from packaging.version import Version

MAX_METADATA_BYTES = 2 * 1024 * 1024
MAX_WHEELS = 512


class InputError(ValueError):
    """The input is incomplete, invalid or outside the supported limits."""


@dataclass(frozen=True)
class Artifact:
    """A wheel basename and its METADATA, optionally with a PyPI wheel URL."""

    filename: str
    metadata: bytes
    url: str | None = None


def parse_filename(filename: str) -> tuple[str, Version, frozenset[Tag]]:
    """Validate a wheel basename before allowing compressed tag expansion."""
    if len(filename) > 512 or not re.fullmatch(r"[A-Za-z0-9_.!+-]+\.whl", filename):
        raise InputError(f"Invalid wheel filename: {filename[:100]!r}")
    parts = filename[:-4].split("-")
    if len(parts) not in (5, 6) or any(
        not re.fullmatch(r"[a-zA-Z0-9_.]+", part) for part in parts[-3:]
    ):
        raise InputError(f"Invalid wheel filename: {filename!r}")
    if math.prod(part.count(".") + 1 for part in parts[-3:]) > 1024:
        raise InputError(f"Too many compressed tags: {filename}")
    try:
        canonicalize_name(parts[0], validate=True)
        name, version, _, tags = parse_wheel_filename(filename)
    except ValueError as exc:
        raise InputError(f"Invalid wheel filename: {filename!r}") from exc
    return name, version, tags
