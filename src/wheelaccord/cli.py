"""Command-line interface for Wheel Accord."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import __version__
from .compare import compare
from .local import read_wheels
from .model import InputError
from .pypi import fetch_latest, fetch_release
from .render import html_report, json_report, markdown_report, text_report


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="wheelaccord",
        description="Compare dependency declarations in wheels of one Python release.",
        epilog="Exit status: 0 agree, 1 differ, 2 incomplete check or invalid input.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)

    check = commands.add_parser("check", help="inspect local wheels offline")
    check.add_argument(
        "paths",
        type=Path,
        nargs="+",
        metavar="PATH",
        help="wheel file or directory of wheels (immediate children by default)",
    )
    check.add_argument(
        "-r", "--recursive", action="store_true", help="include wheels in nested directories"
    )
    pypi = commands.add_parser("pypi", help="read verified metadata from PyPI")
    pypi.add_argument(
        "pin",
        metavar="NAME[==VERSION]",
        help="an exact pin, or a name for the highest stable release with a non-yanked wheel",
    )
    for command in (check, pypi):
        command.add_argument(
            "-f",
            "--format",
            choices=("text", "json", "markdown", "html"),
            help="default to text, or infer from the output extension",
        )
        command.add_argument(
            "-o",
            "--output",
            type=Path,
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
        fmt = _output_format(args.output, args.format)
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
