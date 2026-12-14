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
from .lockfile import LockPlan
from .model import InputError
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
        lines.extend(["", "No marker example is available. Declarations still differ."])

    lines.extend(["", "Review the build inputs and use common environment markers where possible."])
    return "\n".join(lines) + "\n"


def markdown_report(report: Report) -> str:
    # Code blocks within untrusted metadata must not close the outer block.
    return _markdown(text_report(report))


def _markdown(text: str) -> str:
    return "### Wheel Accord\n\n<pre>" + html.escape(text, quote=False) + "</pre>\n"


def json_report(report: Report) -> str:
    return json.dumps(asdict(report), indent=2) + "\n"


def _hash(text: str) -> str:
    return base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode("ascii")


def html_report(reports: Iterable[Report]) -> str:
    """Embed one or several reports in a standalone, network-independent viewer."""
    data = [asdict(report) for report in reports]
    if not data:
        raise InputError("No completed reports to display")
    if len({(r["project"], r["version"]) for r in data}) != len(data):
        raise InputError("Each release in an HTML report must have a unique project and version")
    return standalone_html(data)


def standalone_html(data: object, lock_note: str = "", *, finder: bool = False) -> str:
    """Inline a hashed script and stylesheet, then insert the escaped JSON last."""
    assets = files("wheelaccord").joinpath("finder" if finder else "viewer")
    payload = json.dumps(data, separators=(",", ":"), sort_keys=finder)
    css = assets.joinpath("style.css").read_text(encoding="utf-8")
    js = assets.joinpath("finder.js" if finder else "report.js").read_text(encoding="utf-8")
    return (
        assets.joinpath("index.html")
        .read_text(encoding="utf-8")
        .replace("__STYLE_HASH__", _hash(css))
        .replace("__SCRIPT_HASH__", _hash(js))
        .replace("/* STYLE */", css)
        .replace("/* SCRIPT */", js)
        .replace("<!-- LOCK -->", html.escape(lock_note))
        .replace("<!-- DATA -->", payload.replace("<", r"\u003c"))
    )


def lock_report(plan: LockPlan, reports: tuple[Report, ...] | None, fmt: str) -> str:
    """Keep a preview distinct from an all-clear verdict, including in JSON."""
    if reports is not None:
        if not reports or len(reports) != len(plan.releases):
            raise InputError("Expected one completed report per selected release")
        for selected, report in zip(plan.releases, reports, strict=True):
            names = {w.filename for group in report.groups for w in group.wheels}
            if report.source != "pypi" or names != selected.wheels.keys():
                raise InputError("The compared wheels do not match the selection in uv.lock")
    skipped = {
        "other_sources": plan.other_sources,
        "too_few_wheels": plan.too_few_wheels,
        "filtered": plan.filtered,
    }
    releases = [{"pin": item.pin, "wheel_count": len(item.wheels)} for item in plan.releases]
    different = sum(report.status == "differ" for report in reports or ())
    status = "preview" if reports is None else ("differ" if different else "agree")
    note = (
        f"Skipped entries: {plan.other_sources} from other sources, "
        f"{plan.too_few_wheels} with fewer than two wheels, {plan.filtered} filtered out."
    )
    if fmt in {"json", "html"}:
        data = {
            "schema_version": 1,
            "source": "uv.lock",
            "status": status,
            "skipped": skipped,
            "releases": releases,
            "reports": [asdict(report) for report in reports or ()],
        }
        if fmt == "json":
            return json.dumps(data, indent=2) + "\n"
        if not reports:
            raise InputError(
                "Offline preview supports text, JSON or Markdown. Use --fetch for HTML."
            )
        return standalone_html(data, note)
    lines = [
        f"uv.lock  {status.upper()}  {len(releases)} selected PyPI releases / "
        f"{sum(len(r.wheels) for r in plan.releases)} locked wheels",
        note,
    ]
    if reports is None:
        lines.append("Offline preview only. No metadata was fetched or compared.")
        lines.extend(f"  {len(item.wheels):>3}  {item.pin}" for item in plan.releases)
    else:
        lines.append(f"Releases with differences: {different}. Only locked wheels were checked.")
        for report in reports:
            lines.extend(["", text_report(report).rstrip()])
    text = "\n".join(lines) + "\n"
    return _markdown(text) if fmt == "markdown" else text
