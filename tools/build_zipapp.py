"""Build a standalone .pyz offline from a local Wheel Accord wheel and pinned packaging."""

from __future__ import annotations

import argparse
import hashlib
import re
import tempfile
from email.parser import BytesHeaderParser
from io import BytesIO
from pathlib import Path
from zipfile import BadZipFile, ZipFile, ZipInfo

PIN = Path(__file__).with_name("packaging.txt")
MAIN = b"""import sys

if sys.version_info < (3, 10):
    raise SystemExit("Wheel Accord requires Python 3.10 or newer.")

from wheelaccord.cli import main
raise SystemExit(main())
"""


def _verified_dependency(path: Path) -> tuple[str, BytesIO]:
    pin = re.fullmatch(
        r"packaging==([0-9.]+) --hash=sha256:([a-f0-9]{64})", PIN.read_text("ascii").strip()
    )
    if not pin:
        raise ValueError(f"Invalid packaging pin in {PIN}")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != pin[2]:
        raise ValueError(f"SHA-256 mismatch for packaging=={pin[1]}")
    return pin[1], BytesIO(data)


def _members(wheel: Path | BytesIO, package: str, version: str | None = None) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    with ZipFile(wheel) as archive:
        headers = [p for p in archive.namelist() if re.fullmatch(r"[^/]+\.dist-info/METADATA", p)]
        if len(headers) != 1:
            raise ValueError(f"Expected one METADATA file for {package}")
        header = headers[0]
        metadata = BytesHeaderParser().parsebytes(archive.read(header))
        directory = header.split("/")[0]
        if (
            metadata.get("Name") != package
            or not metadata.get("Version")
            or directory != f"{package}-{metadata['Version']}.dist-info"
            or (version is not None and version != metadata["Version"])
        ):
            raise ValueError(f"Unexpected wheel identity for {package}")

        # Keep resources and attribution. Wheel install records do not describe a zipapp.
        for member in archive.infolist():
            path = member.filename
            if member.is_dir() or not (
                path == header or path.startswith((f"{package}/", f"{directory}/licenses/"))
            ):
                continue
            if (
                path != member.orig_filename
                or "\\" in path
                or {"", ".", "..", "__pycache__", "tests"}.intersection(path.split("/"))
                or path.endswith((".pyc", ".pyo", ".so", ".pyd"))
                or path in files
            ):
                raise ValueError(f"Unexpected or duplicate wheel path: {path!r}")
            files[path] = archive.read(member)

    required = {f"{package}/__init__.py", f"{directory}/licenses/LICENSE"}
    if package == "wheelaccord":
        required.add("wheelaccord/cli.py")
    for license_file in metadata.get_all("License-File", []):
        required.add(f"{directory}/licenses/{license_file}")
    missing = required.difference(files)
    if missing:
        raise ValueError(f"Missing wheel files: {sorted(missing)}")
    return files


def build(project: Path, dependency: Path, output: Path) -> None:
    if output.suffix != ".pyz" or output.resolve() in {project.resolve(), dependency.resolve()}:
        raise ValueError("Choose a distinct .pyz output path")
    version, verified = _verified_dependency(dependency)
    files = _members(project, "wheelaccord")
    files.update(_members(verified, "packaging", version))
    files["__main__.py"] = MAIN

    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        target = Path(temp) / "app.pyz"
        # Stored entries avoid zlib version differences across build hosts.
        with ZipFile(target, "w", allowZip64=False) as app:
            for path, data in sorted(files.items()):
                entry = ZipInfo(path, (1980, 1, 1, 0, 0, 0))
                entry.create_system = 3
                entry.external_attr = 0o100644 << 16
                app.writestr(entry, data)
        target.replace(output)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_wheel", type=Path)
    parser.add_argument("packaging_wheel", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        build(args.project_wheel, args.packaging_wheel, args.output)
    except (BadZipFile, OSError, ValueError, RuntimeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
