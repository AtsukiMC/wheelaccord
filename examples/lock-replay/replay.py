"""Compare a universal uv lock with the requirements in its target wheels."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from base64 import urlsafe_b64encode
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo

UV_VERSION = "0.13.15"
KERNEL = "wa-kernel"
# (sys_platform, wheel platform tag, uv target triple, required package)
TARGETS = (
    ("linux", "manylinux_2_17_x86_64", "x86_64-unknown-linux-gnu", "wa-linux-addon"),
    ("win32", "win_amd64", "x86_64-pc-windows-msvc", "wa-win-addon"),
)
TABLE_HEADER = "Case    Target Installed             Required              uv pip check"


def member(path: str) -> ZipInfo:
    info = ZipInfo(path)
    # Make the archive identical on Windows and POSIX builders.
    info.create_system = 3
    info.external_attr = 0o100644 << 16
    return info


def wheel(directory: Path, name: str, platform: str, requires: tuple[str, ...] = ()) -> None:
    """Make a metadata-only distribution with stable ZIP timestamps and a complete RECORD."""
    stem = f"{name.replace('-', '_')}-1.0"
    info = f"{stem}.dist-info"
    tag = f"py3-none-{platform}"
    files = {
        f"{info}/METADATA": (
            f"Metadata-Version: 2.3\nName: {name}\nVersion: 1.0\n"
            + "".join(f"Requires-Dist: {req}\n" for req in requires)
            + "\n"
        ),
        f"{info}/WHEEL": (
            f"Wheel-Version: 1.0\nGenerator: lock-replay\nRoot-Is-Purelib: true\nTag: {tag}\n\n"
        ),
    }
    record = ""
    with ZipFile(directory / f"{stem}-{tag}.whl", "x") as archive:
        for path, text in files.items():
            data = text.encode("utf-8")
            digest = urlsafe_b64encode(sha256(data).digest()).decode().rstrip("=")
            archive.writestr(member(path), data)
            record += f"{path},sha256={digest},{len(data)}\n"
        archive.writestr(member(f"{info}/RECORD"), record + f"{info}/RECORD,,\n")


def generate(root: Path, *, dependencies: tuple[str, ...] | None) -> None:
    """Use the supplied declarations on both platforms, or simulate a host-specific build."""
    root.mkdir(parents=True)
    (root / "dist").mkdir()
    (root / "support").mkdir()
    (root / "pyproject.toml").write_text(
        '[project]\nname = "wa-app"\nversion = "1.0"\nrequires-python = ">=3.10"\n'
        f'dependencies = ["{KERNEL}==1.0"]\n',
        encoding="utf-8",
        newline="\n",
    )
    for _, tag, _, addon in TARGETS:
        requires = (f"{addon}==1.0",) if dependencies is None else dependencies
        wheel(root / "dist", KERNEL, tag, requires)
        wheel(root / "support", addon, "any")


def replay(root: Path, uv: str, scratch: Path) -> int:
    def run(*args: str, status: int = 0) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(
            [uv, "--no-config", "--no-cache", "--no-python-downloads", "--offline", *args],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode != status:
            raise SystemExit(
                f"uv {' '.join(args)} returned {result.returncode}, expected {status}\n"
                f"{result.stdout}{result.stderr}"
            )
        return result

    # Never inherit settings such as UV_PROJECT_ENVIRONMENT or VIRTUAL_ENV.
    env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT") if k in os.environ}
    env.update(TMPDIR=str(scratch), TEMP=str(scratch), TMP=str(scratch))
    version = run("--version").stdout.strip()
    if version.split()[:2] != ["uv", UV_VERSION]:
        raise SystemExit(f"Expected uv {UV_VERSION}, found {version}")
    options = ("--no-index", "--no-build", "--python", sys.executable)
    run("lock", "--find-links", "dist", "--find-links", "support", *options)
    lock = (root / "uv.lock").read_text(encoding="utf-8")
    if any(path.name not in lock for path in (root / "dist").glob("*.whl")):
        raise SystemExit("Expected both target wheels in the lock")

    failures = 0
    for platform, _, target, addon in TARGETS:
        venv = str(scratch / f"{root.name}-{platform}")
        env["UV_PROJECT_ENVIRONMENT"] = venv
        run("sync", "--frozen", "--python-platform", target, *options)
        installed = set(run("pip", "freeze", "--python", venv).stdout.splitlines())
        if len(installed) != 2 or f"{KERNEL}==1.0" not in installed:
            raise SystemExit(f"Expected {KERNEL} and one add-on, got {installed}")
        actual = (installed - {f"{KERNEL}==1.0"}).pop()
        required = f"{addon}==1.0"
        missing = actual != required
        check = run(
            "pip", "check", "--python", venv, "--python-platform", target, status=int(missing)
        )
        if missing and f"requires `{required}`, but it's not installed" not in check.stderr:
            raise SystemExit(f"Unexpected check failure: {check.stderr}")
        print(f"{root.name:6}  {platform:5}  {actual:20}  {required:20}  {check.returncode}")
        failures += missing
    return failures


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new directory for the wheels and lockfiles")
    parser.add_argument("--fixtures-only", action="store_true", help="generate wheels without uv")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("choose a new output directory")
    with TemporaryDirectory() as tmp:
        scratch = Path(tmp).resolve()
        cases = scratch / "cases"
        marked = tuple(
            f'{addon}==1.0; sys_platform == "{platform}"' for platform, _, _, addon in TARGETS
        )
        generate(cases / "broken", dependencies=None)
        generate(cases / "fixed", dependencies=marked)
        if not args.fixtures_only:
            uv = shutil.which("uv")
            if not uv:
                parser.error(f"install uv=={UV_VERSION} or use --fixtures-only")
            uv = os.path.abspath(uv)
            print(TABLE_HEADER)
            broken = replay(cases / "broken", uv, scratch)
            fixed = replay(cases / "fixed", uv, scratch)
            if (broken, fixed) != (1, 0):
                raise SystemExit(
                    f"Expected 1 then 0 missing dependencies, got {broken} then {fixed}"
                )
        shutil.copytree(cases, args.output)


if __name__ == "__main__":
    main()
