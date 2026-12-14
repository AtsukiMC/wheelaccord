"""Read hash-verified Core Metadata from PyPI without downloading wheel archives."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from http.client import HTTPException, HTTPSConnection
from time import monotonic
from typing import Any
from urllib.parse import unquote

from packaging.utils import canonicalize_name
from packaging.version import Version

from . import __version__
from .model import MAX_METADATA_BYTES, MAX_WHEELS, Artifact, InputError, parse_filename

_INDEX_TYPE = "application/vnd.pypi.simple.v1+json"
_FILE_HOST = "files.pythonhosted.org"
_FILE_ORIGIN = f"https://{_FILE_HOST}"
_MAX_INDEX_BYTES = 32 * 1024 * 1024
_MAX_UNIQUE_BYTES = 32 * 1024 * 1024
_WORKERS = 4
_RELEASE_SECONDS = 120


@dataclass(frozen=True)
class _Wheel:
    filename: str
    url: str
    digest: str


def _remaining(deadline: float) -> float:
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise InputError("PyPI release lookup timed out")
    return remaining


def _get(host: str, path: str, limit: int, deadline: float, accept: str = "*/*") -> bytes:
    # Send the path to a fixed TLS host. Never follow a Location header.
    conn = HTTPSConnection(host, timeout=min(15, _remaining(deadline)))
    headers = {
        "User-Agent": f"wheelaccord/{__version__} (+https://github.com/AtsukiMC/wheelaccord)",
        "Accept": accept,
    }
    try:
        conn.request("GET", path, headers=headers)
        with conn.getresponse() as response:
            if response.status != 200:
                raise InputError(f"HTTP {response.status} from {host}{path}")
            if accept == _INDEX_TYPE and response.headers.get_content_type() != _INDEX_TYPE:
                raise InputError("Expected PyPI Simple API JSON")
            expected = response.length
            if expected is not None and expected > limit:
                raise InputError(f"Response exceeds {limit} bytes for {host}{path}")
            data = bytearray()
            while True:
                _remaining(deadline)
                chunk = response.read1(min(65536, limit + 1 - len(data)))
                if not chunk:
                    break
                data.extend(chunk)
                if len(data) > limit:
                    raise InputError(f"Response exceeds {limit} bytes for {host}{path}")
            if expected is not None and len(data) != expected:
                raise InputError(f"Truncated response for {host}{path}")
            return bytes(data)
    except (HTTPException, OSError) as exc:
        raise InputError(f"Could not read {host}{path}: {exc}") from exc
    finally:
        conn.close()


def _project_name(name: str) -> str:
    if len(name) > 512 or not re.fullmatch(r"[A-Za-z0-9_.-]+", name):
        raise InputError("Expected a PyPI project name such as numpy")
    try:
        return canonicalize_name(name, validate=True)
    except ValueError as exc:
        raise InputError("Invalid PyPI project name") from exc


def parse_pin(pin: str) -> tuple[str, Version]:
    """Validate an exact PyPI selector and normalize its name without network access."""
    project, _, version = pin.partition("==")
    if len(pin) > 512 or not re.fullmatch(r"[A-Za-z0-9_.+!-]+", version):
        raise InputError("Expected an exact PyPI pin NAME==VERSION, e.g. numpy==2.3.2")
    name = _project_name(project)
    try:
        return name, Version(version)
    except ValueError as exc:
        raise InputError("Invalid version in NAME==VERSION; use a PEP 440 version") from exc


def _index(name: str, deadline: float) -> bytes:
    return _get("pypi.org", f"/simple/{name}/", _MAX_INDEX_BYTES, deadline, _INDEX_TYPE)


def _wheel(file: dict[str, object], filename: str) -> _Wheel:
    url = file.get("url")
    if not isinstance(url, str) or len(url) > 4096 or not url.startswith(_FILE_ORIGIN):
        raise InputError(f"Expected PyPI file URL for {filename}")
    path = url.removeprefix(_FILE_ORIGIN)
    match = re.fullmatch(r"/packages/(?:[A-Za-z0-9_-]+/)*([A-Za-z0-9_.+!%-]+)", path)
    if not match or unquote(match[1]) != filename:
        raise InputError(f"Invalid PyPI file URL for {filename}")

    # PEP 714 gives the new key priority even when it explicitly says false.
    metadata = file.get(
        "core-metadata", file.get("dist-info-metadata", file.get("data-dist-info-metadata"))
    )
    digest = metadata.get("sha256") if isinstance(metadata, dict) else None
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", digest):
        raise InputError(f"No verifiable Core Metadata SHA-256 for {filename}")
    return _Wheel(filename, url, digest.lower())


def _project_data(index: bytes, name: str) -> dict[str, Any]:
    if len(index) > _MAX_INDEX_BYTES:
        raise InputError("PyPI project index exceeds 32 MiB")
    try:
        data = json.loads(index.decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        raise InputError("Invalid PyPI index JSON") from exc
    if not isinstance(data, dict) or not isinstance(data.get("files"), list):
        raise InputError("Expected a PyPI project with a file list")
    meta = data.get("meta")
    api = meta.get("api-version") if isinstance(meta, dict) else None
    if not isinstance(api, str) or not re.fullmatch(r"1\.[0-9]+", api):
        raise InputError("Unsupported PyPI Simple API version")
    project = data.get("name")
    if not isinstance(project, str) or canonicalize_name(project) != name:
        raise InputError("PyPI returned a different project")
    return data


def _all_files(data: dict[str, Any]) -> Iterator[tuple[str, dict[str, object]]]:
    for file in data["files"]:
        if not isinstance(file, dict) or not isinstance(filename := file.get("filename"), str):
            raise InputError("Missing PyPI filename")
        yield filename, file


def _files(index: bytes, name: str) -> Iterator[tuple[str, dict[str, object]]]:
    for filename, file in _all_files(_project_data(index, name)):
        if filename.lower().endswith(".whl"):
            yield filename, file


def _wheels(index: bytes, name: str, version: Version | None) -> list[_Wheel]:
    """Choose the release first, then require complete metadata for that release."""
    selected = version
    candidates: list[tuple[str, dict[str, object]]] = []
    for filename, file in _files(index, name):
        yanked = file.get("yanked", False)
        if yanked is True or isinstance(yanked, str):  # Includes an empty reason string.
            continue

        # An index also includes historic releases with obsolete wheel tags. Only
        # skip files we can identify as a different version before validating tags.
        version_field = filename[:-4].partition("-")[2].partition("-")[0]
        if len(version_field) > 512:
            raise InputError("Oversized version in PyPI wheel filename")
        try:
            listed_version = Version(version_field)
        except ValueError as exc:
            raise InputError(f"Invalid version in PyPI filename: {filename[:100]!r}") from exc
        if version is None:
            if listed_version.is_prerelease:
                continue
            if selected is None or listed_version > selected:
                selected = listed_version
                candidates.clear()
        # Keep one excess item as evidence of overflow. A later version in this
        # unsorted index may still supersede the provisional selection.
        if listed_version == selected and len(candidates) <= MAX_WHEELS:
            candidates.append((filename, file))

    if selected is None:
        raise InputError(
            f"No non-yanked stable wheels for {name} on PyPI; pin pre-releases explicitly"
        )
    if not candidates:
        raise InputError(f"No non-yanked wheels for {name}=={selected} on PyPI")
    if len(candidates) > MAX_WHEELS:
        raise InputError(f"PyPI release exceeds {MAX_WHEELS} wheels")
    wheels: dict[str, _Wheel] = {}
    for filename, file in candidates:
        if file.get("yanked", False) is not False:
            raise InputError(f"Invalid PyPI yanked flag for {filename[:100]!r}")
        wheel_name, _, _ = parse_filename(filename)
        if wheel_name != name or filename in wheels:
            raise InputError(f"Unexpected or duplicate PyPI wheel: {filename}")
        wheels[filename] = _wheel(file, filename)
    return [wheels[key] for key in sorted(wheels)]


def _release(name: str, version: Version | None) -> list[Artifact]:
    deadline = monotonic() + _RELEASE_SECONDS
    wheels = _wheels(_index(name, deadline), name, version)
    return _artifacts(wheels, deadline)


def fetch_release(pin: str) -> list[Artifact]:
    """Get all non-yanked wheels' metadata for an exact NAME==VERSION pin."""
    return _release(*parse_pin(pin))


def fetch_latest(name: str) -> list[Artifact]:
    """Get the highest stable version with any non-yanked wheel, including singletons."""
    return _release(_project_name(name), None)


def fetch_locked(pin: str, wheels: Mapping[str, str]) -> list[Artifact]:
    """Get metadata only for wheel basenames mapped to lowercase SHA-256 hex digests.

    The archive hash is checked against the PyPI index. No wheel is downloaded.
    Only the sidecar's hash is checked against the actual bytes.
    """
    name, version = parse_pin(pin)
    if not isinstance(wheels, Mapping) or not 1 <= len(wheels) <= MAX_WHEELS:
        raise InputError(f"Expected between 1 and {MAX_WHEELS} locked wheels")
    expected: dict[str, str] = {}
    for filename, digest in wheels.items():
        if not isinstance(filename, str) or filename in expected:
            raise InputError("Invalid or duplicate locked wheel filename")
        try:
            identity = parse_filename(filename)[:2]
        except InputError:
            # A caller may have passed a credential-bearing URL instead of a basename.
            raise InputError("Invalid locked wheel filename") from None
        if identity != (name, version):
            raise InputError(f"Locked wheel does not match {name}=={version}: {filename}")
        if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
            raise InputError(f"Invalid locked archive SHA-256 for {filename}")
        expected[filename] = digest

    # Only the index can supply a URL. Verify even files sharing a metadata hash.
    deadline = monotonic() + _RELEASE_SECONDS
    selected: dict[str, _Wheel] = {}
    for filename, file in _files(_index(name, deadline), name):
        if filename not in expected:
            continue
        if filename in selected:
            raise InputError(f"Duplicate locked wheel in PyPI index: {filename}")
        if file.get("yanked", False) is not False:
            raise InputError(f"Locked wheel is yanked or has an invalid yanked flag: {filename}")
        hashes = file.get("hashes")
        archive = hashes.get("sha256") if isinstance(hashes, dict) else None
        if not isinstance(archive, str) or archive.lower() != expected[filename]:
            raise InputError(f"PyPI archive SHA-256 missing or different from lock: {filename}")
        selected[filename] = _wheel(file, filename)
    if missing := expected.keys() - selected.keys():
        raise InputError(f"Locked wheel missing from PyPI: {min(missing)}")
    return _artifacts([selected[key] for key in sorted(selected)], deadline)


def _artifacts(wheels: list[_Wheel], deadline: float) -> list[Artifact]:
    representatives: dict[str, _Wheel] = {}
    for wheel in wheels:
        representatives.setdefault(wheel.digest, wheel)

    def download(wheel: _Wheel) -> bytes:
        path = wheel.url.removeprefix(_FILE_ORIGIN) + ".metadata"
        content = _get(_FILE_HOST, path, MAX_METADATA_BYTES, deadline)
        if not content or hashlib.sha256(content).hexdigest() != wheel.digest:
            raise InputError(f"Core Metadata SHA-256 check failed for {wheel.filename}")
        return content

    # Limit both concurrency and the number of pending responses held in memory.
    unique = list(representatives.values())
    by_digest: dict[str, bytes] = {}
    size = 0
    with ThreadPoolExecutor(max_workers=_WORKERS) as executor:
        for start in range(0, len(unique), _WORKERS):
            batch = unique[start : start + _WORKERS]
            for wheel, content in zip(batch, executor.map(download, batch), strict=True):
                size += len(content)
                if size > _MAX_UNIQUE_BYTES:
                    raise InputError("PyPI metadata exceeds the per-release byte limit")
                by_digest[wheel.digest] = content
    return [Artifact(w.filename, by_digest[w.digest], w.url) for w in wheels]
