"""Read hash-verified Core Metadata from PyPI without downloading wheel archives."""

from __future__ import annotations

import hashlib
import json
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from http.client import HTTPException, HTTPSConnection
from time import monotonic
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


def _pin(pin: str) -> tuple[str, Version]:
    match = re.fullmatch(r"([A-Za-z0-9_.-]+)==([A-Za-z0-9_.+!-]+)", pin)
    if match and len(pin) <= 512:
        try:
            return canonicalize_name(match[1], validate=True), Version(match[2])
        except ValueError as exc:
            raise InputError("Invalid project name or version in PyPI pin") from exc
    raise InputError("Expected a PyPI pin of the form NAME==VERSION")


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


def _wheels(index: bytes, name: str, version: Version) -> list[_Wheel]:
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

    wheels: dict[str, _Wheel] = {}
    for file in data["files"]:
        if not isinstance(file, dict) or not isinstance(filename := file.get("filename"), str):
            raise InputError("Missing PyPI filename")
        if not filename.lower().endswith(".whl"):
            continue
        yanked = file.get("yanked", False)
        if not isinstance(yanked, (bool, str)):
            raise InputError("Invalid PyPI yanked flag")
        if yanked is not False:  # Includes an empty reason string.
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
        if listed_version != version:
            continue
        wheel_name, _, _ = parse_filename(filename)
        if wheel_name != name or filename in wheels:
            raise InputError(f"Unexpected or duplicate PyPI wheel: {filename}")
        if len(wheels) >= MAX_WHEELS:
            raise InputError(f"PyPI release exceeds {MAX_WHEELS} wheels")
        wheels[filename] = _wheel(file, filename)
    if not wheels:
        raise InputError(f"No non-yanked wheels for {name}=={version} on PyPI")
    return [wheels[key] for key in sorted(wheels)]


def fetch_release(pin: str) -> list[Artifact]:
    """Get every non-yanked wheel's metadata, fetching once per advertised SHA-256."""
    name, version = _pin(pin)
    deadline = monotonic() + _RELEASE_SECONDS
    index = _get("pypi.org", f"/simple/{name}/", _MAX_INDEX_BYTES, deadline, _INDEX_TYPE)
    wheels = _wheels(index, name, version)
    return _artifacts(wheels, deadline)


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
