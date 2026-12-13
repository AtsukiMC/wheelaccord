"""Run the composite action without installing anything into the caller's Python."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def dependency(directory: str) -> Path:
    # pip checks the pinned hash. Import directly from the pure Python wheel
    # so the caller's environment and the workspace are never on sys.path.
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-m",
            "pip",
            "--isolated",
            "--disable-pip-version-check",
            "download",
            "--only-binary=:all:",
            "--no-deps",
            "--require-hashes",
            "--retries",
            "2",
            "--timeout",
            "15",
            "--dest",
            directory,
            "-r",
            str(ROOT / "tools" / "packaging.txt"),
        ],
        cwd=directory,
        timeout=120,
        check=True,
    )
    (wheel,) = Path(directory).glob("packaging-*.whl")
    return wheel


def check(path: Path) -> int:
    from wheelaccord.compare import compare
    from wheelaccord.local import read_wheels
    from wheelaccord.model import InputError
    from wheelaccord.render import json_report, markdown_report

    try:
        report = compare(read_wheels([path]))
    except InputError as exc:
        # Do not expose untrusted wheel text to the workflow command parser.
        print(f"Wheel Accord: {exc}".replace("##[", "# #[").replace("::", ": :"), file=sys.stderr)
        return 2
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        newline="\n",
        suffix=".json",
        prefix="wheelaccord-",
        dir=os.environ["RUNNER_TEMP"],
        delete=False,
    ) as output:
        output.write(json_report(report))
    summary = markdown_report(report)
    if len(summary.encode()) > 1_000_000:
        summary = f"Wheel Accord: **{report.status}**. See the JSON report for details.\n"
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as stream:
        stream.write(summary)
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as stream:
        print(f"report={output.name}", file=stream)
    print(f"Wheel Accord: {report.status} ({report.wheel_count} wheels)")
    return 0 if report.status == "agree" else 1


def main() -> int:
    if sys.version_info < (3, 10):
        print("Wheel Accord needs Python 3.10 or later.", file=sys.stderr)
        return 2
    path = os.environ["WHEELACCORD_PATH"]
    if not path:
        print("Expected a nonempty wheel directory.", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory() as directory:
        try:
            packaging = dependency(directory)
        except (OSError, subprocess.SubprocessError) as exc:
            print(f"Cannot download pinned packaging wheel: {exc}", file=sys.stderr)
            return 2
        sys.path[:0] = [str(ROOT / "src"), str(packaging)]
        return check(Path(path))


if __name__ == "__main__":
    status = main()
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as stream:
        print(f"status={('agree', 'differ', 'error')[status]}", file=stream)
    raise SystemExit(status)
