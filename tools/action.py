"""Run the composite action without installing anything into the caller's Python."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from wheelaccord.compare import Report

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
            "--no-input",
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
        # Index responses and pip diagnostics are not workflow commands.
        capture_output=True,
    )
    wheels = list(Path(directory).glob("packaging-*.whl"))
    if len(wheels) != 1 or not wheels[0].is_file():
        raise ValueError("Expected exactly one downloaded packaging wheel.")
    return wheels[0]


def _runner_path(name: str) -> Path:
    value = os.environ.get(name, "")
    path = Path(value).absolute()
    if not value.strip() or "\r" in str(path) or "\n" in str(path):
        raise ValueError(f"Expected a single-line path in {name}.")
    return path


def _append(path: Path, text: str) -> None:
    with path.open("a", encoding="utf-8", newline="\n") as stream:
        stream.write(text)


def _error(message: str) -> None:
    # Flatten control characters and neutralize both workflow command syntaxes,
    # including overlapping delimiters in filenames.
    text = "".join(c if c.isprintable() else " " for c in message[:1500])
    text = re.sub(r":(?=:)", ": ", text.replace("##[", "# #["))
    print(f"Wheel Accord: {text}", file=sys.stderr)


def check(path: Path, *, recursive: bool = False) -> Report:
    with tempfile.TemporaryDirectory() as directory:
        try:
            wheel = dependency(directory)
        except subprocess.CalledProcessError as exc:
            raise RuntimeError(
                f"Cannot download pinned packaging wheel (pip exit {exc.returncode}). "
                "Check that pip is available, the index is reachable and the file matches the pin."
            ) from exc
        except (OSError, subprocess.SubprocessError) as exc:
            raise RuntimeError(f"Cannot download pinned packaging wheel: {exc}") from exc
        sys.path[:0] = [str(ROOT / "src"), str(wheel)]
        try:
            from wheelaccord.compare import compare
            from wheelaccord.local import read_wheels

            return compare(read_wheels([path], recursive=recursive))
        finally:
            del sys.path[:2]


def _publish(report: Report, temp: Path, summary_path: Path, output: Path) -> None:
    from wheelaccord.render import html_report, json_report, markdown_report

    summary = markdown_report(report)
    if len(summary.encode("utf-8")) > 1_000_000:
        summary = f"Wheel Accord: **{report.status}**. See the JSON or HTML report for details.\n"

    # Publish the paths together, after both files and the job summary have
    # been written. Failed publication must not leave partial reports behind.
    with ExitStack() as rollback:
        folder = Path(tempfile.mkdtemp(dir=temp, prefix="wheelaccord-"))
        rollback.callback(folder.rmdir)
        data, page = folder / "wheelaccord.json", folder / "wheelaccord.html"
        rollback.callback(data.unlink, missing_ok=True)
        rollback.callback(page.unlink, missing_ok=True)
        data.write_text(json_report(report), encoding="utf-8", newline="\n")
        page.write_text(html_report([report]), encoding="utf-8", newline="\n")
        with output.open("a", encoding="utf-8", newline="\n") as stream:
            _append(summary_path, summary)
            stream.write(
                f"report={data}\nhtml-report={page}\n"
                f"wheel-count={report.wheel_count}\ngroup-count={len(report.groups)}\n"
                f"status={report.status}\n"
            )
        rollback.pop_all()


def main() -> int:
    try:
        if sys.version_info < (3, 10):
            raise ValueError("Wheel Accord needs Python 3.10 or later.")
        path = os.environ.get("WHEELACCORD_PATH", "")
        if not path.strip():
            raise ValueError("Expected a nonempty wheel directory.")
        recursive = os.environ.get("WHEELACCORD_RECURSIVE", "false")
        if recursive not in ("true", "false"):
            raise ValueError('Expected recursive to be "true" or "false".')
        output = _runner_path("GITHUB_OUTPUT")
        summary = _runner_path("GITHUB_STEP_SUMMARY")
        temp = _runner_path("RUNNER_TEMP")
        if output == summary:
            raise ValueError("GITHUB_OUTPUT and GITHUB_STEP_SUMMARY must be separate files.")
        report = check(Path(path), recursive=recursive == "true")
        _publish(report, temp, summary, output)
    except (ImportError, OSError, ValueError, RuntimeError) as exc:
        _error(str(exc))
        try:
            _append(_runner_path("GITHUB_OUTPUT"), "status=error\n")
        except (OSError, ValueError) as output_error:
            _error(f"Cannot write GITHUB_OUTPUT: {output_error}")
        return 2
    print(f"Wheel Accord: {report.status} ({report.wheel_count} wheels)")
    return 0 if report.status == "agree" else 1


if __name__ == "__main__":
    raise SystemExit(main())
