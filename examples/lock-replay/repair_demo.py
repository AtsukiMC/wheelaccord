"""Apply wheelaccord fix to the replay's broken release, rebuild and test both targets."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from replay import KERNEL, TABLE_HEADER, UV_VERSION, generate, replay

# This is the library's source project, distinct from the consuming wa-app.
PROJECT = """[project]
name = "wa-kernel"
version = "1.0"
dependencies = [
    "wa-linux-addon==1.0",
]
"""


def accord(*args: str | Path, status: int = 0) -> str:
    result = subprocess.run(
        [sys.executable, "-m", "wheelaccord", *args], capture_output=True, text=True, timeout=30
    )
    if result.returncode != status:
        raise SystemExit(
            f"wheelaccord {args[0]} returned {result.returncode}, expected {status}\n"
            f"{result.stdout}{result.stderr}"
        )
    return result.stdout


def check(directory: Path, expected: str) -> list[list[str]]:
    data = json.loads(accord("check", directory, "-f", "json", status=int(expected == "differ")))
    if (
        data["status"] != expected
        or data["project"] != KERNEL
        or data["version"] != "1.0"
        or data["wheel_count"] != 2
    ):
        raise SystemExit(f"Expected two {KERNEL} 1.0 wheels with status {expected} in {directory}")
    print(f"wheelaccord check  {directory.parent.name}/dist  {data['status']}")
    return [group["requires_dist"] for group in data["groups"]]


def read_dependencies(path: Path) -> tuple[str, ...]:
    if sys.version_info >= (3, 11):
        import tomllib

        project = tomllib.loads(path.read_text(encoding="utf-8"))["project"]
        dependencies = project.pop("dependencies")
        if (
            project != {"name": KERNEL, "version": "1.0"}
            or not isinstance(dependencies, list)
            or not all(isinstance(item, str) for item in dependencies)
        ):
            raise SystemExit("Unexpected project in repaired.toml")
        return tuple(dependencies)
    raise SystemExit("This example requires Python 3.11 or newer to read repaired.toml")


def repair(cases: Path, output: Path) -> Path:
    broken = cases / "broken" / "dist"
    check(broken, "differ")
    reference = check(cases / "fixed" / "dist", "agree")
    output.mkdir()
    original, repaired = output / "pyproject.toml", output / "repaired.toml"
    original.write_text(PROJECT, encoding="utf-8", newline="\n")
    accord("fix", broken, "--project", original, "-o", repaired)
    if original.read_bytes() != PROJECT.encode():
        raise SystemExit("fix changed the original project")

    # Build from the actual TOML strings. The manually fixed release is
    # only a reference for comparing the normalized declarations.
    rebuilt = output / "after"
    dependencies = read_dependencies(repaired)
    print("Rebuilding both wheels from repaired.toml")
    for dependency in dependencies:
        print(f"  {dependency}")
    generate(rebuilt, dependencies=dependencies)
    if check(rebuilt / "dist", "agree") != reference:
        raise SystemExit("Rebuilt declarations differ from the manually corrected release")
    return rebuilt


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", type=Path, help="an existing replay.py output directory")
    parser.add_argument("--skip-uv", action="store_true", help="stop after checking rebuilt wheels")
    args = parser.parse_args()
    destination = args.cases / "repair"
    if destination.exists() or destination.is_symlink():
        parser.error("repair output already exists, start with a fresh replay")
    if not all((args.cases / case / "dist").is_dir() for case in ("broken", "fixed")):
        parser.error("run replay.py first to prepare broken/dist and fixed/dist")
    with TemporaryDirectory() as tmp:
        scratch = Path(tmp).resolve()
        output = scratch / "repair"
        rebuilt = repair(args.cases, output)
        if not args.skip_uv:
            uv = shutil.which("uv")
            if not uv:
                parser.error(f"install uv=={UV_VERSION} or use --skip-uv")
            print(TABLE_HEADER)
            if replay(rebuilt, str(Path(uv).absolute()), scratch):
                raise SystemExit("The repaired lock still misses a required dependency")
        shutil.copytree(output, destination)
    print(f"Review {destination / 'repaired.toml'}")


if __name__ == "__main__":
    main()
