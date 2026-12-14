"""Command-line interface for Wheel Accord."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import __version__
from .compare import compare
from .local import read_wheels
from .lockfile import compare_lock, read_lock
from .model import InputError
from .pypi import fetch_latest, fetch_release
from .render import html_report, json_report, lock_report, markdown_report, text_report
from .repair import repair


def _path(value: str) -> Path:
    # An unset shell variable must never turn into a scan of the working tree.
    if not value:
        raise argparse.ArgumentTypeError("expected a non-empty path")
    return Path(value)


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="wheelaccord",
        description="Compare wheel dependency declarations and propose fixes for review.",
        epilog="Exit status: 0 agree, preview or proposal, 1 differ, 2 incomplete or invalid.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)

    check = commands.add_parser("check", help="inspect local wheels offline")
    fix = commands.add_parser(
        "fix", allow_abbrev=False, help="propose OS markers for differing local wheels"
    )
    for local in (check, fix):
        local.add_argument(
            "paths",
            type=_path,
            nargs="+",
            metavar="PATH",
            help="wheel file or directory of wheels (immediate children by default)",
        )
        local.add_argument(
            "-r", "--recursive", action="store_true", help="include wheels in nested directories"
        )
    fix.add_argument(
        "--project", type=_path, metavar="FILE", help="read a matching pyproject.toml (3.11+)"
    )
    fix.add_argument(
        "-o", "--output", type=_path, metavar="FILE", help="write a review copy with --project"
    )
    pypi = commands.add_parser("pypi", help="read verified metadata from PyPI")
    pypi.add_argument(
        "pin",
        metavar="NAME[==VERSION]",
        help="an exact pin, or a name for the highest stable release with a non-yanked wheel",
    )
    lock = commands.add_parser(
        "lock",
        allow_abbrev=False,
        help="inspect multi-wheel PyPI dependencies in uv.lock (Python 3.11+)",
        description="Inspect public PyPI wheel sets in uv.lock with Python 3.11 or later.",
        epilog=(
            "Preview supports text, JSON and Markdown. HTML requires --fetch. "
            "Use --only to limit which projects are sent to PyPI (25 releases per fetch)."
        ),
    )
    lock.add_argument(
        "path", nargs="?", type=_path, default=Path("uv.lock"), help="default: uv.lock"
    )
    mode = lock.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--preview", action="store_true", help="list the selection offline, without a verdict"
    )
    mode.add_argument(
        "--fetch", action="store_true", help="contact PyPI to compare selected locked wheels"
    )
    lock.add_argument(
        "--only", metavar="NAME", action="append", default=[], help="select a project (repeatable)"
    )
    for command in (check, pypi, lock):
        command.add_argument(
            "-f",
            "--format",
            choices=("text", "json", "markdown", "html"),
            help="default to text, or infer from the output extension",
        )
        command.add_argument(
            "-o",
            "--output",
            type=_path,
            metavar="FILE",
            help="write to a new file instead of standard output",
        )
    return parser.parse_args(argv)


def _output_format(path: Path | None, selected: str | None) -> str:
    if path is None:
        return selected or "text"
    # Refuse before any requests. Exclusive creation below also covers races.
    if path.exists() or path.is_symlink():
        raise InputError(f"Output already exists: {str(path)!r}. Choose a new file.")
    if not path.parent.is_dir():
        raise InputError(f"Output directory does not exist: {str(path.parent)!r}")
    return selected or {
        ".htm": "html",
        ".html": "html",
        ".json": "json",
        ".md": "markdown",
        ".markdown": "markdown",
    }.get(path.suffix.lower(), "text")


def _write(content: str, path: Path | None) -> None:
    if path is not None:
        with path.open("x", encoding="utf-8", newline="\n") as output:
            output.write(content)
        return
    try:
        if hasattr(sys.stdout, "buffer") and not sys.stdout.isatty():
            # Keep redirected JSON and HTML byte-identical on Windows.
            sys.stdout.buffer.write(content.encode("utf-8"))
        else:
            sys.stdout.write(content)
        sys.stdout.flush()
    except OSError:
        # A second failed flush at interpreter shutdown would change exit 2 to 120.
        if sys.__stdout__ is not None and sys.stdout is sys.__stdout__:
            with open(os.devnull, "wb") as sink:
                os.dup2(sink.fileno(), sys.stdout.fileno())
        raise


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        if args.command == "fix":
            inputs = read_wheels(args.paths, recursive=args.recursive)
            proposal = repair(compare(inputs), project=args.project, output=args.output)
            _write(proposal, None)
            return 0
        fmt = _output_format(args.output, args.format)
        if args.command == "lock":
            plan = read_lock(args.path, only=args.only)
            reports = compare_lock(plan) if args.fetch else None
            _write(lock_report(plan, reports, fmt), args.output)
            return int(any(item.status == "differ" for item in reports or ()))
        if args.command == "check":
            inputs = read_wheels(args.paths, recursive=args.recursive)
        else:
            inputs = fetch_release(args.pin) if "=" in args.pin else fetch_latest(args.pin)
        report = compare(inputs)
        if fmt == "html":
            content = html_report([report])
        elif fmt == "json":
            content = json_report(report)
        elif fmt == "markdown":
            content = markdown_report(report)
        else:
            content = text_report(report)
        _write(content, args.output)
    except (InputError, OSError, UnicodeError) as exc:
        print(f"wheelaccord: {exc}", file=sys.stderr)
        return 2
    return 0 if report.status == "agree" else 1
