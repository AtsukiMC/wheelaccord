"""Render reports without exposing untrusted HTML or direct dependency URLs."""

from __future__ import annotations

import base64
import hashlib
import html
import json
from collections.abc import Iterable
from dataclasses import asdict
from importlib.resources import files

from .compare import Report
from .probes import Example


def _example(example: Example) -> Iterable[str]:
    env = example.environment
    extra = f" [{env['extra']}]" if env["extra"] else ""
    yield (
        f"  {example.target_group} vs {example.other_group} on "
        f"CPython {env['python_full_version']} / {env['sys_platform']} "
        f"{env['platform_machine']}{extra}"
    )
    if not example.other_accepts_python:
        yield f"    {example.other_group} excludes this Python version"
    if not example.other_declares_extra:
        yield f"    {example.other_group} does not declare [{env['extra']}]"
    if example.target_only:
        yield f"    Only {example.target_group}: {', '.join(example.target_only)}"
    if example.other_only:
        yield f"    Only {example.other_group}: {', '.join(example.other_only)}"


def text_report(report: Report) -> str:
    count = len(report.groups)
    heading = (
        f"{report.project}=={report.version}  {report.status.upper()}  "
        f"{report.wheel_count} wheels / {count} group{'s' if count != 1 else ''}"
    )
    distinct = len({wheel.metadata_sha256 for group in report.groups for wheel in group.wheels})
    lines = [heading, f"{distinct} distinct METADATA hash{'es' if distinct != 1 else ''}"]
    if report.status == "agree":
        lines.append("Requires-Dist, Provides-Extra and Requires-Python agree.")
        return "\n".join(lines) + "\n"

    lines.extend(["", "Groups (one filename per group)"])
    for group in report.groups:
        lines.append(f"  {group.id}  {len(group.wheels):>3}  {group.wheels[0].filename}")

    lines.extend(["", "Declarations that differ (groups where present)"])
    for delta in report.differences:
        lines.append(f"  {', '.join(delta.groups)}  {delta.field}: {delta.value}")

    if report.examples:
        lines.extend(["", "Marker examples (synthetic environments)"])
        for example in report.examples:
            lines.extend(_example(example))
    else:
        lines.extend(
            ["", "No difference found in sampled environments. Declarations still differ."]
        )

    lines.extend(["", "Review the build inputs and use common environment markers where possible."])
    return "\n".join(lines) + "\n"


def markdown_report(report: Report) -> str:
    # Code blocks within untrusted metadata must not close the outer block.
    return "### Wheel Accord\n\n<pre>" + html.escape(text_report(report), quote=False) + "</pre>\n"


def json_report(report: Report) -> str:
    return json.dumps(asdict(report), indent=2) + "\n"


def _hash(text: str) -> str:
    return base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode("ascii")


def html_report(reports: Iterable[Report]) -> str:
    """Embed one or several reports in a standalone, network-independent viewer."""
    assets = files("wheelaccord").joinpath("viewer")
    payload = json.dumps([asdict(report) for report in reports], separators=(",", ":"))
    css = assets.joinpath("style.css").read_text(encoding="utf-8")
    js = assets.joinpath("report.js").read_text(encoding="utf-8")
    return (
        assets.joinpath("index.html")
        .read_text(encoding="utf-8")
        .replace("__STYLE_HASH__", _hash(css))
        .replace("__SCRIPT_HASH__", _hash(js))
        .replace("/* STYLE */", css)
        .replace("/* SCRIPT */", js)
        .replace("<!-- DATA -->", payload.replace("<", r"\u003c"))
    )
