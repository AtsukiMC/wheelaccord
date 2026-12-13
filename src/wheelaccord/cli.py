"""Command-line interface for Wheel Accord."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .compare import compare
from .local import read_wheels
from .model import InputError
from .pypi import fetch_release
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
        help="wheel file or directory of wheels (non-recursive)",
    )
    pypi = commands.add_parser("pypi", help="read verified metadata from PyPI")
    pypi.add_argument("pin", metavar="NAME==VERSION", help="an exact release, e.g. openmm==8.3.1")
    for command in (check, pypi):
        command.add_argument(
            "-f",
            "--format",
            choices=("text", "json", "markdown", "html"),
            default="text",
            help="report format (default: text)",
        )
        command.add_argument(
            "-o",
            "--output",
            type=Path,
            metavar="FILE",
            help="write to a new file instead of standard output",
        )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        inputs = read_wheels(args.paths) if args.command == "check" else fetch_release(args.pin)
        report = compare(inputs)
        if args.format == "html":
            content = html_report([report])
        elif args.format == "json":
            content = json_report(report)
        elif args.format == "markdown":
            content = markdown_report(report)
        else:
            content = text_report(report)
        if args.output is None:
            if hasattr(sys.stdout, "buffer") and not sys.stdout.isatty():
                # Keep redirected JSON and HTML byte-identical on Windows.
                sys.stdout.buffer.write(content.encode("utf-8"))
            else:
                sys.stdout.write(content)
        else:
            with args.output.open("x", encoding="utf-8", newline="\n") as output:
                output.write(content)
    except (InputError, OSError, UnicodeError) as exc:
        print(f"wheelaccord: {exc}", file=sys.stderr)
        return 2
    return 0 if report.status == "agree" else 1
