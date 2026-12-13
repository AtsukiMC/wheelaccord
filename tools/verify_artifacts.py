"""Check built files and run the isolated zipapp against both replay cases."""

from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import json
import subprocess
import sys
import tarfile
from email.parser import BytesHeaderParser
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from jsonschema import Draft202012Validator

from wheelaccord import __version__
from wheelaccord.compare import compare
from wheelaccord.local import read_wheels
from wheelaccord.render import json_report

ROOT = Path(__file__).resolve().parents[1]
STEM = f"wheelaccord-{__version__}"


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise SystemExit(reason)


def package_files() -> dict[str, Path]:
    package = ROOT / "src" / "wheelaccord"
    return {
        source.relative_to(ROOT / "src").as_posix(): source
        for source in package.rglob("*")
        if source.is_file() and "__pycache__" not in source.parts
    }


def verify_wheel(path: Path) -> None:
    info = f"{STEM}.dist-info"
    resources = package_files()
    expected = set(resources) | {
        f"{info}/{name}"
        for name in ("entry_points.txt", "RECORD", "METADATA", "WHEEL", "licenses/LICENSE")
    }
    with ZipFile(path) as wheel:
        names = wheel.namelist()
        require(wheel.testzip() is None, "Wheel CRC failure")
        require(len(names) == len(expected) and set(names) == expected, "Unexpected wheel contents")
        for filename, source in resources.items():
            require(wheel.read(filename) == source.read_bytes(), f"Wrong content in {filename}")
        metadata = BytesHeaderParser().parsebytes(wheel.read(f"{info}/METADATA"))
        require(
            metadata["Name"] == "wheelaccord" and metadata["Version"] == __version__,
            "Wrong release",
        )
        require(metadata["Requires-Python"] == ">=3.10", "Wrong Python floor")
        require(metadata.get_all("Requires-Dist") == ["packaging>=26.3"], "Unexpected dependency")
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
        entries = list(csv.reader(wheel.read(record).decode().splitlines()))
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


def verify_source(path: Path) -> None:
    with tarfile.open(path, "r:gz") as archive:
        members = archive.getmembers()
        names = {entry.name for entry in members}
        require(len(names) == len(members), "Duplicate source archive members")
        for entry in members:
            parts = Path(entry.name).parts
            require(
                entry.isfile()
                and parts[0] == STEM
                and not {"..", ".scratch", ".git", "__pycache__"}.intersection(parts),
                f"Unexpected source archive member {entry.name}",
            )
            if parts[1:] == ("PKG-INFO",):
                continue
            source = ROOT.joinpath(*parts[1:])
            contents = archive.extractfile(entry)
            require(
                contents is not None
                and source.is_file()
                and source.read_bytes() == contents.read(),
                f"Stale or unexpected source: {entry.name}",
            )
        for filename in ("LICENSE", "pyproject.toml", "tests/test_cli.py", "PKG-INFO"):
            require(f"{STEM}/{filename}" in names, f"Missing source: {filename}")
        expected = {f"{STEM}/src/{name}" for name in package_files()}
        require(expected <= names, f"Missing packaged sources: {sorted(expected - names)}")


def verify_zipapp(path: Path, cases: Path, wheel: Path, dependency: Path) -> None:
    with TemporaryDirectory() as folder:
        rebuilt = Path(folder) / "wheelaccord.pyz"
        subprocess.run(
            [
                sys.executable,
                "-I",
                "-S",
                str(ROOT / "tools/build_zipapp.py"),
                str(wheel),
                str(dependency),
                str(rebuilt),
            ],
            check=True,
            timeout=30,
        )
        require(rebuilt.read_bytes() == path.read_bytes(), "Zipapp does not match a clean rebuild")

    with ZipFile(path) as bundle:
        require(bundle.testzip() is None, "Zipapp CRC failure")
        require(bundle.namelist() == sorted(set(bundle.namelist())), "Inconsistent zipapp paths")
        for filename, source in package_files().items():
            require(bundle.read(filename) == source.read_bytes(), f"Wrong zipapp file: {filename}")
        for original in (wheel, dependency):
            with ZipFile(original) as archive:
                licenses = [name for name in archive.namelist() if ".dist-info/licenses/" in name]
                require(bool(licenses), f"Missing licenses: {original}")
                for name in licenses:
                    require(bundle.read(name) == archive.read(name), f"License mismatch: {name}")
    version = subprocess.check_output(
        [sys.executable, "-I", "-S", str(path), "--version"], timeout=15
    )
    require(version.decode().strip() == f"wheelaccord {__version__}", "Wrong zipapp version")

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
        require(
            result.stdout.decode().splitlines() == json_report(expected).splitlines(),
            "JSON differs",
        )
        validator.validate(json.loads(result.stdout))
        html = subprocess.run([*cmd, "html"], capture_output=True, timeout=15)
        require(
            html.returncode == status and b'id="data"' in html.stdout, "HTML viewer not bundled"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dist", type=Path)
    parser.add_argument("cases", type=Path)
    parser.add_argument("dependency", type=Path, help="the pinned packaging wheel")
    args = parser.parse_args()
    wheel = args.dist / f"{STEM}-py3-none-any.whl"
    verify_wheel(wheel)
    verify_source(args.dist / f"{STEM}.tar.gz")
    verify_zipapp(args.dist / "wheelaccord.pyz", args.cases, wheel, args.dependency)
    print(f"{STEM}: verified wheel, source distribution, standalone application and report schema")


if __name__ == "__main__":
    main()
