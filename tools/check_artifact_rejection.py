"""Prove the offline release check accepts a build and rejects damaged copies."""

from __future__ import annotations

import argparse
import base64
import hashlib
import subprocess
import sys
import tarfile
from io import BytesIO
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from wheelaccord import __version__

STEM = f"wheelaccord-{__version__}"
INFO = f"{STEM}.dist-info"
RECORD = f"{INFO}/RECORD"
VERIFIER = Path(__file__).with_name("verify_artifacts.py")


def rewrite_wheel(path: Path, files: dict[str, bytes], name: str, contents: bytes) -> None:
    # Keep all hashes valid unless the RECORD itself is under test. A bad
    # checksum should never mask a missing release metadata check.
    files = {**files, name: contents}
    if name != RECORD:
        rows = []
        for filename, data in files.items():
            if filename != RECORD:
                digest = (
                    base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=")
                )
                rows.append(f"{filename},sha256={digest},{len(data)}\n")
        files[RECORD] = ("".join(rows) + f"{RECORD},,\n").encode()
    with ZipFile(path, "w") as archive:
        for filename, data in files.items():
            archive.writestr(filename, data)


def rewrite_source(original: Path, path: Path, name: str, contents: bytes | None) -> None:
    target = f"{STEM}/{name}"
    with tarfile.open(original) as source, tarfile.open(path, "w:gz") as archive:
        for member in source:
            if member.name != target:
                archive.addfile(member, source.extractfile(member))
        if contents is not None:
            entry = tarfile.TarInfo(target)
            entry.size = len(contents)
            archive.addfile(entry, BytesIO(contents))


def check(original: Path, cases: Path, dependency: Path, dist: Path) -> None:
    wheel = dist / f"{STEM}-py3-none-any.whl"
    source = dist / f"{STEM}.tar.gz"
    app = dist / "wheelaccord.pyz"
    for path in (wheel, source, app):
        copyfile(original / path.name, path)

    count = 0

    def verify(reason: str | None = None, pin: Path = dependency) -> None:
        nonlocal count
        result = subprocess.run(
            [sys.executable, VERIFIER, dist, cases, pin], capture_output=True, text=True, timeout=45
        )
        if reason is None:
            if result.returncode:
                raise SystemExit(f"Clean build rejected: {result.stderr}")
        elif (
            result.returncode not in (1, 2)
            or reason not in result.stderr
            or "Traceback" in result.stderr
        ):
            raise SystemExit(
                f"Expected rejection for {reason!r}, got {result.returncode}: {result.stderr}"
            )
        else:
            count += 1

    verify()
    with ZipFile(wheel) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    meta, tag = f"{INFO}/METADATA", f"{INFO}/WHEEL"
    for name, contents, reason in (
        (
            tag,
            files[tag].replace(b"Wheel-Version: 1.0", b"Wheel-Version: 9.0"),
            "Wrong WHEEL Wheel-Version",
        ),
        (tag, files[tag].replace(b"py3-none-any", b"py2-none-any"), "Wrong WHEEL Tag"),
        (tag, files[tag] + b"Tag: py3-none-any\n", "Wrong WHEEL Tag"),
        (tag, files[tag].replace(b"true", b"false"), "Wrong WHEEL Root-Is-Purelib"),
        (
            meta,
            files[meta].replace(f"\nVersion: {__version__}\n".encode(), b"\nVersion: 0.0.0\n"),
            "Wrong METADATA Version",
        ),
        (meta, b"Version: 0.0.0\n" + files[meta], "Wrong METADATA Version"),
        (
            meta,
            files[meta].replace(b"License-Expression: MIT", b"License-Expression: BSD"),
            "Wrong METADATA License-Expression",
        ),
        (meta, files[meta] + b"changed", "Stale long description"),
        (f"{INFO}/licenses/LICENSE", b"changed", "License mismatch"),
        ("wheelaccord/cli.py", b"stale", "Wrong content in wheelaccord/cli.py"),
        (
            "wheelaccord/finder/finder.js",
            b"stale",
            "Wrong content in wheelaccord/finder/finder.js",
        ),
        ("wheelaccord/cache.pyc", b"cache", "Unexpected wheel contents"),
        (RECORD, files[RECORD] + b"\n", "Malformed RECORD"),
        (RECORD, files[RECORD].replace(b"sha256=", b"sha256=0", 1), "Bad RECORD: "),
    ):
        rewrite_wheel(wheel, files, name, contents)
        verify(reason)
    # rewrite_wheel stores entries uncompressed, so a same-size edit to the
    # WHEEL body can damage its CRC without changing the central directory.
    rewrite_wheel(wheel, files, tag, files[tag])
    wheel.write_bytes(wheel.read_bytes().replace(files[tag], b"x" * len(files[tag]), 1))
    verify("Wheel CRC failure")
    copyfile(original / wheel.name, wheel)

    for name, data, reason in (
        ("tests/test_local.py", None, "Missing sources"),
        ("tools/check_artifact_rejection.py", None, "Missing sources"),
        ("action.yml", None, "Missing sources"),
        ("CHANGELOG.md", None, "Missing sources"),
        ("docs/lock.schema.json", None, "Missing sources"),
        ("src/wheelaccord/finder/index.html", None, "Missing sources"),
        ("PKG-INFO", b"Name: stale\n", "Stale source"),
        ("src/wheelaccord/cli.py", b"stale", "Stale source"),
        (".gitattributes", b"unexpected", "Unexpected or duplicate source"),
        ("tests/__pycache__/test.pyc", b"cache", "Unexpected or duplicate source"),
    ):
        rewrite_source(original / source.name, source, name, data)
        verify(reason)
    damaged = bytearray((original / source.name).read_bytes())
    damaged[-8] ^= 1  # CRC32 in the gzip trailer
    source.write_bytes(damaged)
    verify("CRC check failed")
    copyfile(original / source.name, source)

    extra = dist / "wheelaccord-0.0.0-py3-none-any.whl"
    copyfile(wheel, extra)
    verify("Unexpected release file")
    extra.unlink()
    app.write_bytes(app.read_bytes() + b"changed")
    verify("Zipapp does not match a clean rebuild")
    copyfile(original / app.name, app)
    pin = dist.parent / dependency.name
    pin.write_bytes(dependency.read_bytes() + b"changed")
    verify("SHA-256 mismatch for packaging", pin)

    report = dist / "example.json"
    report.write_bytes(b"{}\n")
    lines = [
        f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n".encode()
        for path in sorted(dist.iterdir())
    ]
    manifest = dist / "SHA256SUMS"
    valid = b"".join(lines)
    manifest.write_bytes(valid)
    verify()
    for damaged_manifest in (
        b"".join(lines[1:]),
        valid + lines[0],
        valid[:64].upper() + valid[64:],
        valid.replace(b"  ", b" *", 1),
        valid.replace(b"  ", b"  ../", 1),
    ):
        manifest.write_bytes(damaged_manifest)
        verify("SHA256SUMS does not match")
    manifest.write_bytes(valid)
    report.write_bytes(b'{"stale":true}\n')
    verify("SHA256SUMS does not match")
    print(f"{STEM}: accepted the build and rejected {count} damaged copies")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dist", type=Path)
    parser.add_argument("cases", type=Path)
    parser.add_argument("dependency", type=Path, help="the pinned packaging wheel")
    args = parser.parse_args()
    with TemporaryDirectory() as folder:
        dist = Path(folder) / "dist"
        dist.mkdir()
        check(args.dist, args.cases, args.dependency, dist)


if __name__ == "__main__":
    main()
