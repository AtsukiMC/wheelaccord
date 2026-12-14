"""Read local wheel metadata without importing, installing or extracting anything."""

from __future__ import annotations

import io
import os
import posixpath
import stat
import zlib
from collections.abc import Iterable, Iterator
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile, ZipInfo

from packaging.utils import canonicalize_name
from packaging.version import Version

from .model import MAX_METADATA_BYTES, MAX_WHEELS, Artifact, InputError, parse_filename

_MAX_TOTAL_METADATA_BYTES = 64 * 1024 * 1024
_MAX_ARCHIVE_READ_BYTES = 16 * 1024 * 1024
_MAX_RECURSIVE_ENTRIES = 10_000
_MAX_RECURSIVE_DEPTH = 32


class _WheelReader(io.BufferedReader):
    """Limit ZIP directory and member reads, without a size cap on native wheels."""

    _consumed = 0

    def read(self, size: int | None = -1, /) -> bytes:
        # ZipFile reads the whole central directory before it exposes member sizes.
        limit = _MAX_ARCHIVE_READ_BYTES - self._consumed
        if size is None or size < 0:
            # A read-to-EOF request normally covers only the ZIP footer.
            size = max(0, os.fstat(self.fileno()).st_size - self.tell())
        data = super().read(min(size, limit + 1))
        if len(data) > limit:
            raise BadZipFile("ZIP directory and METADATA exceed the archive read limit")
        self._consumed += len(data)
        return data


def _metadata_member(archive: ZipFile, name: str, version: Version) -> ZipInfo:
    directory = None
    metadata = None
    for member in archive.infolist():
        # Detect aliases even on hosts where a backslash is a literal filename
        # character. Only the exact, case-sensitive ZIP member is acceptable.
        path = posixpath.normpath(member.filename.replace("\\", "/")).lstrip("/")
        root, slash, rest = path.partition("/")
        if not root.lower().endswith(".dist-info"):
            continue
        if (not slash and not member.is_dir()) or (directory is not None and root != directory):
            raise BadZipFile("expected exactly one top-level .dist-info directory")
        directory = root
        if rest.partition("/")[0].lower() == "metadata":
            if member.orig_filename != f"{root}/METADATA":
                raise BadZipFile("ambiguous .dist-info/METADATA path")
            if metadata is not None:
                raise BadZipFile("duplicate .dist-info/METADATA")
            metadata = member

    if metadata is None or directory is None:
        raise BadZipFile("missing top-level .dist-info/METADATA")
    distribution, _, release = directory.removesuffix(".dist-info").partition("-")
    if len(directory) > 512 or release.strip() != release or "-" in release:
        raise BadZipFile("invalid .dist-info directory name")
    # Earlier wheel producers used mixed case and dots in distribution names.
    if canonicalize_name(distribution, validate=True) != name or Version(release) != version:
        raise BadZipFile(".dist-info directory does not match the wheel filename")
    file_type = stat.S_IFMT(metadata.external_attr >> 16)
    if file_type not in (0, stat.S_IFREG) or metadata.external_attr & stat.FILE_ATTRIBUTE_DIRECTORY:
        raise BadZipFile("expected a regular .dist-info/METADATA file")
    if metadata.compress_type not in (ZIP_STORED, ZIP_DEFLATED):
        raise BadZipFile("unsupported METADATA compression")
    if metadata.file_size > MAX_METADATA_BYTES:
        raise BadZipFile(f"METADATA exceeds {MAX_METADATA_BYTES} bytes")
    return metadata


def _read_wheel(path: Path) -> Artifact:
    name, version, _ = parse_filename(path.name)
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            raise BadZipFile("expected a regular wheel file, not a symlink or special file")
        with _WheelReader(io.FileIO(path, "r")) as stream, ZipFile(stream) as archive:
            member = _metadata_member(archive, name, version)
            with archive.open(member) as contents:
                data = contents.read(MAX_METADATA_BYTES + 1)
            if not data or len(data) != member.file_size:
                raise BadZipFile("empty or truncated METADATA")
    except (
        OSError,
        BadZipFile,
        EOFError,
        ValueError,
        RuntimeError,
        OverflowError,
        zlib.error,
    ) as exc:
        raise InputError(f"cannot read {path.name!r}: {str(exc)[:200]!r}") from exc
    return Artifact(path.name, data)


def _directory(info: os.stat_result) -> bool:
    # Windows junctions can be reported as directories even with lstat().
    attributes = getattr(info, "st_file_attributes", 0)
    return stat.S_ISDIR(info.st_mode) and not attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT


def _entries(directory: Path, *, recursive: bool) -> Iterator[tuple[os.DirEntry[str], bool]]:
    try:
        with os.scandir(directory) as entries:
            for entry in entries:
                descend = recursive and _directory(entry.stat(follow_symlinks=False))
                yield entry, descend
    except OSError as exc:
        raise InputError(f"cannot scan {str(directory)!r}: {str(exc)!r}") from exc


def _expand(paths: Iterable[Path], *, recursive: bool) -> Iterator[Path]:
    scanned = 0
    for source in paths:
        try:
            info = source.lstat()
        except (OSError, ValueError) as exc:
            raise InputError(f"cannot inspect {str(source)!r}: {str(exc)!r}") from exc
        if not _directory(info):
            if not stat.S_ISREG(info.st_mode):
                raise InputError(
                    f"expected a regular wheel file or directory (no symlinks): {str(source)!r}"
                )
            yield source
            continue

        # Close each directory before opening another. One budget covers all
        # supplied roots, including unrelated files and empty directories.
        found = False
        pending = [(source, 0)]
        while pending:
            directory, depth = pending.pop()
            for entry, descend in _entries(directory, recursive=recursive):
                scanned += 1
                if recursive and scanned > _MAX_RECURSIVE_ENTRIES:
                    raise InputError(f"recursive scan exceeds {_MAX_RECURSIVE_ENTRIES} entries")
                if descend:
                    if depth >= _MAX_RECURSIVE_DEPTH:
                        raise InputError(f"recursive scan exceeds depth {_MAX_RECURSIVE_DEPTH}")
                    pending.append((Path(entry.path), depth + 1))
                elif entry.name.lower().endswith(".whl"):
                    found = True
                    yield Path(entry.path)
        if not found:
            raise InputError(f"no wheels in {str(source)!r}")


def read_wheels(paths: Iterable[Path], *, recursive: bool = False) -> list[Artifact]:
    """Read explicit wheels and directories, descending into subdirectories only on request."""
    files: dict[str, Path] = {}
    for path in _expand(paths, recursive=recursive):
        if path.name in files:
            raise InputError(f"duplicate wheel filename {path.name!r}")
        if len(files) >= MAX_WHEELS:
            raise InputError(f"expected at most {MAX_WHEELS} wheels")
        files[path.name] = path
    if not files:
        raise InputError("expected at least one wheel")

    artifacts = []
    total = 0
    for filename in sorted(files):
        artifact = _read_wheel(files[filename])
        total += len(artifact.metadata)
        if total > _MAX_TOTAL_METADATA_BYTES:
            raise InputError(f"combined METADATA exceeds {_MAX_TOTAL_METADATA_BYTES} bytes")
        artifacts.append(artifact)
    return artifacts
