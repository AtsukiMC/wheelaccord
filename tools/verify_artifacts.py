"""Check built files and run the isolated zipapp against both replay cases."""

from __future__ import annotations

import argparse
import base64
import csv
import gzip
import hashlib
import json
import stat
import subprocess
import sys
import tarfile
from datetime import date
from email.parser import BytesHeaderParser
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile

from jsonschema import Draft202012Validator

from wheelaccord import __version__, bundle
from wheelaccord.compare import Report, compare
from wheelaccord.local import read_wheels
from wheelaccord.render import html_report, json_report, standalone_html

ROOT = Path(__file__).resolve().parents[1]
STEM = f"wheelaccord-{__version__}"


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise SystemExit(reason)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def verify_dist(dist: Path, required: set[Path]) -> None:
    assets = set(dist.iterdir())
    require(required <= assets, f"Missing release files: {sorted(required - assets)}")
    manifest = dist / "SHA256SUMS"
    for path in assets:
        require(
            stat.S_ISREG(path.lstat().st_mode)
            and not any(char in path.name for char in "\r\n\\")
            and (
                path in required or path == manifest or path.suffix in {".html", ".json", ".jsonl"}
            ),
            f"Unexpected release file: {path.name}",
        )
    if manifest in assets:
        # Derive every path from the checked directory. Never open a path
        # supplied by the manifest, even for a failed check.
        lines = sorted(
            f"{sha256_file(path)}  {path.name}\n".encode() for path in assets - {manifest}
        )
        require(
            manifest.stat().st_size == sum(map(len, lines))
            and sorted(manifest.read_bytes().splitlines(keepends=True)) == lines,
            "SHA256SUMS does not match the release files",
        )


def package_files() -> dict[str, Path]:
    package = ROOT / "src" / "wheelaccord"
    assets = (
        "py.typed",
        "viewer/index.html",
        "viewer/report.js",
        "viewer/style.css",
        "finder/index.html",
        "finder/finder.js",
        "finder/style.css",
    )
    paths = [*package.glob("[a-z_]*.py"), *(package / name for name in assets)]
    return {source.relative_to(ROOT / "src").as_posix(): source for source in paths}


def source_files() -> set[Path]:
    # Keep this independent of Hatch's include rules. A checkout file alone
    # doesn't make a local report or build output part of the release.
    required = {
        ".gitignore",
        "LICENSE",
        "pyproject.toml",
        "action.yml",
        "README.md",
        "README.ja.md",
        "CHANGELOG.md",
        "CONTRIBUTING.md",
        "SECURITY.md",
        "tools/development.txt",
        "tools/packaging.txt",
        "study/README.md",
    }
    paths = {ROOT / name for name in required} | set(package_files().values())
    for pattern in (
        "docs/**/*.md",
        "docs/**/*.png",
        "docs/**/*.schema.json",
        "tests/**/*.py",
        "examples/*/*.py",
        "examples/*/README.md",
        "study/*.py",
        "tools/*.py",
    ):
        for path in ROOT.glob(pattern):
            if not any(
                p.startswith(".") or p == "__pycache__" for p in path.relative_to(ROOT).parts
            ):
                paths.add(path)
    return paths


def verify_metadata(wheel: ZipFile, info: str) -> bytes:
    data = wheel.read(f"{info}/METADATA")
    metadata = BytesHeaderParser().parsebytes(data)
    require(not metadata.defects, "Malformed METADATA")
    for key, value in {
        "Name": "wheelaccord",
        "Version": __version__,
        "Requires-Python": ">=3.10",
        "Requires-Dist": "packaging>=26.3",
        "License-Expression": "MIT",
        "License-File": "LICENSE",
        "Description-Content-Type": "text/markdown",
    }.items():
        require(metadata.get_all(key) == [value], f"Wrong METADATA {key}")
    require(metadata.get_all("Metadata-Version") in (["2.4"], ["2.5"]), "Wrong Metadata-Version")
    require("Provides-Extra" not in metadata, "Unexpected extra")
    require(
        data.partition(b"\n\n")[2] == (ROOT / "README.md").read_bytes(), "Stale long description"
    )

    headers = BytesHeaderParser().parsebytes(wheel.read(f"{info}/WHEEL"))
    require(not headers.defects and "Build" not in headers, "Unexpected WHEEL metadata")
    for key, value in {
        "Wheel-Version": "1.0",
        "Root-Is-Purelib": "true",
        "Tag": "py3-none-any",
    }.items():
        require(headers.get_all(key) == [value], f"Wrong WHEEL {key}")
    return data


def verify_wheel(path: Path) -> bytes:
    info = f"{STEM}.dist-info"
    resources = package_files()
    expected = set(resources) | {
        f"{info}/{name}"
        for name in ("entry_points.txt", "RECORD", "METADATA", "WHEEL", "licenses/LICENSE")
    }
    with ZipFile(path) as wheel:
        names = wheel.namelist()
        require(len(names) == len(expected) and set(names) == expected, "Unexpected wheel contents")
        for member in wheel.infolist():
            require(
                member.filename == member.orig_filename
                and stat.S_IFMT(member.external_attr >> 16) in (0, stat.S_IFREG),
                f"Unexpected wheel entry: {member.filename}",
            )
        require(wheel.testzip() is None, "Wheel CRC failure")
        for filename, source in resources.items():
            require(wheel.read(filename) == source.read_bytes(), f"Wrong content in {filename}")
        metadata = verify_metadata(wheel, info)
        require(
            wheel.read(f"{info}/licenses/LICENSE") == (ROOT / "LICENSE").read_bytes(),
            "License mismatch",
        )
        require(
            wheel.read(f"{info}/entry_points.txt").decode().strip()
            == "[console_scripts]\nwheelaccord = wheelaccord.cli:main",
            "Wrong console entry point",
        )
        record = f"{info}/RECORD"
        entries = list(csv.reader(wheel.read(record).decode().splitlines(), strict=True))
        require(all(len(row) == 3 for row in entries), "Malformed RECORD")
        require(
            len(entries) == len(names) and {e[0] for e in entries} == expected, "Bad RECORD names"
        )
        for filename, digest, size in entries:
            if filename == record:
                require((digest, size) == ("", ""), "Invalid RECORD self-entry")
                continue
            data = wheel.read(filename)
            value = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=")
            require(
                (digest, size) == ("sha256=" + value, str(len(data))), f"Bad RECORD: {filename}"
            )
    return metadata


def verify_source(path: Path, metadata: bytes) -> None:
    expected = {
        f"{STEM}/{file.relative_to(ROOT).as_posix()}": file.read_bytes() for file in source_files()
    }
    expected[f"{STEM}/PKG-INFO"] = metadata
    with gzip.open(path, "rb") as stream, tarfile.open(fileobj=stream, mode="r:") as archive:
        for member in archive:
            require(
                member.isfile() and member.name in expected,
                f"Unexpected or duplicate source: {member.name}",
            )
            data = expected.pop(member.name)
            contents = archive.extractfile(member)
            require(
                member.size == len(data) and contents is not None and contents.read() == data,
                f"Stale source: {member.name}",
            )
        # tarfile stops at the first end marker. Consume the record padding
        # so gzip verifies its footer, without reading unbounded trailing data.
        padding = stream.read(tarfile.RECORDSIZE + 1)
        require(len(padding) <= tarfile.RECORDSIZE and not any(padding), "Trailing data in sdist")
    require(not expected, f"Missing sources: {sorted(expected)}")


def verify_preview(app: Path, directory: Path, release: Report) -> None:
    # The replay wheels are synthetic. These URLs exist only as lockfile
    # inputs to the offline preview and must never be fetched.
    entries = [
        f'{{ url = "https://files.pythonhosted.org/packages/{wheel.name}", '
        f'hash = "sha256:{sha256_file(wheel)}" }}'
        for wheel in sorted(directory.glob("*.whl"))
    ]
    with TemporaryDirectory() as folder:
        lock = Path(folder) / "uv.lock"
        lock.write_text(
            "version = 1\n[[package]]\n"
            f'name = "{release.project}"\nversion = "{release.version}"\n'
            'source = { registry = "https://pypi.org/simple" }\n'
            f"wheels = [{', '.join(entries)}]\n",
            encoding="utf-8",
        )
        result = subprocess.run(
            [sys.executable, "-I", "-S", app, "lock", lock, "--preview", "-f", "json"],
            capture_output=True,
            timeout=15,
        )
    if sys.version_info < (3, 11):
        require(result.returncode == 2 and b"Python 3.11" in result.stderr, "Missing Python floor")
        return
    require(result.returncode == 0, f"Preview failed: {result.stderr!r}")
    data = json.loads(result.stdout)
    pin = f"{release.project}=={release.version}"
    require(
        data["status"] == "preview"
        and data["reports"] == []
        and data["releases"] == [{"pin": pin, "wheel_count": release.wheel_count}],
        "Wrong standalone preview",
    )


def verify_tools(app: Path, cases: Path) -> None:
    """Run the new commands without a site-packages directory or network."""
    with TemporaryDirectory() as folder:
        root = Path(folder)
        command = [sys.executable, "-I", "-S", str(app)]
        source = root / "requirements.txt"
        source.write_bytes(b"demo==1.0\n")
        pins = subprocess.check_output(
            [*command, "pins", source, "--preview", "-f", "json"], timeout=15
        )
        require(json.loads(pins)["selected"] == ["demo==1.0"], "Incorrect zipapp pin preview")
        proposal = subprocess.check_output([*command, "fix", cases / "broken/dist"], timeout=15)
        require(
            b"sys_platform == 'linux'" in proposal and b"sys_platform == 'win32'" in proposal,
            "Missing marker in zipapp proposal",
        )
        project = {
            "name": "demo",
            "meta": {"api-version": "1.1"},
            "files": [{"filename": "demo-1.0-py3-none-any.whl"}],
        }
        (root / "demo.json").write_bytes(json.dumps(project).encode())
        html = root / "finder.html"
        subprocess.check_output(
            [*command, "bundle", "--index", root, "--as-of", "2026-12-13", "-o", html],
            timeout=15,
        )
        data = bundle.snapshot(root, date(2026, 12, 13))
        require(
            html.read_bytes() == standalone_html(data, finder=True).encode(),
            "Zipapp finder differs",
        )


def verify_zipapp(path: Path, cases: Path, wheel: Path, dependency: Path) -> None:
    with TemporaryDirectory() as folder:
        rebuilt = Path(folder) / "wheelaccord.pyz"
        build = subprocess.run(
            [
                sys.executable,
                "-I",
                "-S",
                str(ROOT / "tools/build_zipapp.py"),
                str(wheel),
                str(dependency),
                str(rebuilt),
            ],
            capture_output=True,
            timeout=30,
        )
        require(build.returncode == 0, f"Clean rebuild failed: {build.stderr!r}")
        require(rebuilt.read_bytes() == path.read_bytes(), "Zipapp does not match a clean rebuild")

    with ZipFile(path) as bundle:
        require(bundle.testzip() is None, "Zipapp CRC failure")
        expected_names = {"__main__.py"}
        for original in (wheel, dependency):
            with ZipFile(original) as archive:
                licenses = {name for name in archive.namelist() if ".dist-info/licenses/" in name}
                require(bool(licenses), f"Missing licenses: {original}")
                for name in archive.namelist():
                    if ".dist-info/" not in name or name.endswith("/METADATA") or name in licenses:
                        expected_names.add(name)
                        require(
                            bundle.read(name) == archive.read(name), f"Wrong zipapp file: {name}"
                        )
        require(bundle.namelist() == sorted(expected_names), "Inconsistent zipapp paths")
    version = subprocess.check_output(
        [sys.executable, "-I", "-S", str(path), "--version"], timeout=15
    )
    require(version.decode().strip() == f"wheelaccord {__version__}", "Wrong zipapp version")
    verify_tools(path, cases)

    schema = json.loads((ROOT / "docs" / "report.schema.json").read_bytes())
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    for name, status in (("broken", 1), ("fixed", 0), ("absent", 2)):
        directory = cases / name / "dist"
        cmd = [sys.executable, "-I", "-S", str(path), "check", str(directory), "-f"]
        result = subprocess.run([*cmd, "json"], capture_output=True, timeout=15)
        require(
            result.returncode == status, f"{name} gave exit {result.returncode}: {result.stderr!r}"
        )
        if status == 2:
            require(
                not result.stdout and b"cannot inspect" in result.stderr, "Expected missing input"
            )
            continue
        expected = compare(read_wheels([directory]))
        require(result.stdout == json_report(expected).encode(), "JSON differs")
        validator.validate(json.loads(result.stdout))
        html = subprocess.run([*cmd, "html"], capture_output=True, timeout=15)
        require(
            html.returncode == status
            and html.stdout == html_report([expected]).encode()
            and b'id="data"' in html.stdout,
            "HTML viewer differs",
        )
        if name == "fixed":
            verify_preview(path, directory, expected)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dist", type=Path)
    parser.add_argument("cases", type=Path)
    parser.add_argument("dependency", type=Path, help="the pinned packaging wheel")
    args = parser.parse_args()
    wheel = args.dist / f"{STEM}-py3-none-any.whl"
    source = args.dist / f"{STEM}.tar.gz"
    app = args.dist / "wheelaccord.pyz"
    try:
        verify_dist(args.dist, {wheel, source, app})
        metadata = verify_wheel(wheel)
        verify_source(source, metadata)
        verify_zipapp(app, args.cases, wheel, args.dependency)
    except (BadZipFile, OSError, EOFError, csv.Error, UnicodeError, tarfile.TarError) as exc:
        parser.error(str(exc))
    print(f"{STEM}: verified wheel, source distribution, standalone application and report schema")


if __name__ == "__main__":
    main()
