"""Exercise the standalone viewer offline, including controls and JSON export."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from jsonschema import Draft202012Validator
from playwright.sync_api import Browser, Dialog, Page, expect, sync_playwright
from referencing import Registry, Resource

from wheelaccord.compare import Report, compare
from wheelaccord.lockfile import LockedRelease, LockPlan
from wheelaccord.model import Artifact
from wheelaccord.render import html_report, json_report, lock_report

DOCS = Path(__file__).resolve().parents[1] / "docs"


def sample(version: str, *, fixed: bool, published: bool = False) -> Report:
    artifacts = []
    for platform, dependency in [("win_amd64", "win"), ("manylinux_2_28_x86_64", "posix")]:
        text = (
            f"Metadata-Version: 2.4\nName: demo\nVersion: {version}\n"
            "Requires-Dist: common\n"
            "Requires-Dist: test; os_name == '</script><script>alert(1)</script>'\n"
        )
        if fixed:
            text += "Requires-Dist: win; sys_platform=='win32'\n"
            text += "Requires-Dist: posix; sys_platform=='linux'\n"
        else:
            text += f"Requires-Dist: {dependency}\n"
        name = f"demo-{version}-py3-none-{platform}.whl"
        if published:
            text += "".join(f"Requires-Dist: extra_lib_{i}\n" for i in range(12))
        url = "https://files.pythonhosted.org/packages/example/" + name if published else None
        artifacts.append(Artifact(name, text.encode(), url))
    return compare(artifacts)


def verify_lock_schema(plan: LockPlan, reports: tuple[Report, ...]) -> None:
    schema = json.loads((DOCS / "lock.schema.json").read_bytes())
    Draft202012Validator.check_schema(schema)
    item = Resource.from_contents(json.loads((DOCS / "report.schema.json").read_bytes()))
    registry = Registry().with_resource("report.schema.json", item)
    validator = Draft202012Validator(schema, registry=registry)
    preview = json.loads(lock_report(plan, None, "json"))
    single = LockPlan(plan.releases[:1], 0, 0, 1)
    agreement = json.loads(lock_report(single, reports[:1], "json"))
    comparison = json.loads(lock_report(plan, reports, "json"))
    for valid in (preview, agreement, comparison):
        validator.validate(valid)
    for invalid in (
        {**preview, "status": "agree"},
        {**agreement, "status": "differ"},
        {**comparison, "status": "agree"},
        {**comparison, "status": "preview"},
        {**comparison, "skipped": {}},
        {**comparison, "releases": []},
        {**agreement, "reports": [{**agreement["reports"][0], "source": "local"}]},
        {**agreement, "reports": [{**agreement["reports"][0], "wheel_count": 1}]},
    ):
        if validator.is_valid(invalid):
            raise AssertionError("Schema accepted a malformed lock report")


def exercise_lock(page: Page, root: Path) -> None:
    reports = (
        sample("1.0", fixed=True, published=True),
        sample("1.1", fixed=False, published=True),
    )
    plan = LockPlan(
        tuple(
            LockedRelease(
                f"demo=={report.version}.0",
                {w.filename: "a" * 64 for group in report.groups for w in group.wheels},
            )
            for report in reports
        ),
        other_sources=1,
        too_few_wheels=2,
        filtered=3,
    )
    verify_lock_schema(plan, reports)
    path = root / "lock.html"
    path.write_text(lock_report(plan, reports, "html"), encoding="utf-8")
    page.emulate_media(color_scheme="dark")
    page.goto(path.as_uri())
    expect(page.locator("h1")).to_have_text("demo 1.1")
    expect(page.locator("#lock-note")).to_contain_text("1 of 2 locked releases with differences")
    expect(page.locator("#lock-note")).to_contain_text("3 filtered out")
    query = page.get_by_label("Filter declarations")
    query.fill("EXTRA_LIB_10")
    expect(page.locator("#matrix")).to_contain_text("No declarations match")
    page.get_by_label("Differences only").uncheck()
    expect(page.locator("#matrix tbody tr")).to_have_count(1)
    expect(page.locator("#matrix")).to_contain_text("extra-lib-10")
    page.locator("#chooser").click()
    page.get_by_label("Comparison result").select_option("agree")
    page.locator("#release-list button").click()
    expect(page.locator("h1")).to_have_text("demo 1.0")
    expect(query).to_have_value("")
    expect(page.locator("#matrix tbody tr")).to_have_count(16)
    with page.expect_download() as download:
        page.get_by_role("button", name="Save JSON").click()
    if json.loads(download.value.path().read_bytes()) != json.loads(
        lock_report(plan, reports, "json")
    ):
        raise AssertionError("Downloaded JSON lost lockfile scope or a release")


def exercise_browser(page: Page) -> None:
    chooser = page.get_by_role("button", name="Browse 2 releases")
    search = page.get_by_label("Project or version")
    popup = page.get_by_role("dialog")
    chooser.focus()
    page.keyboard.press("Enter")
    expect(popup).to_be_visible()
    expect(search).to_be_focused()
    expect(popup.locator("[aria-current]")).to_contain_text("demo==1.0")
    search.fill("unknown")
    expect(popup).to_contain_text("No matching releases")
    search.fill("")
    page.get_by_label("Comparison result").select_option("differ")
    expect(page.locator("#release-count")).to_have_text("1 of 2 releases")
    expect(page.locator("#release-list button")).to_have_count(1)
    page.keyboard.press("Escape")
    expect(popup).to_be_hidden()
    expect(chooser).to_be_focused()
    chooser.click()
    expect(page.locator("#release-list button")).to_have_count(2)
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowDown")
    expect(page.locator("#release-list button").last).to_be_focused()
    page.keyboard.press("ArrowUp")
    page.keyboard.press("ArrowUp")
    expect(search).to_be_focused()
    search.fill("DEMO 1.1")
    page.keyboard.press("Enter")
    expect(popup).to_be_hidden()
    expect(page.locator("h1")).to_have_text("demo 1.1")
    expect(page.locator("h1")).to_be_focused()


def exercise(browser: Browser, root: Path) -> None:
    first, second = sample("1.0", fixed=False), sample("1.1", fixed=True)
    report = root / "offline.html"
    report.write_text(html_report([first, second]), encoding="utf-8")
    page = browser.new_page(offline=True)
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
    page.on("request", lambda req: errors.append(req.url) if req.url.startswith("http") else None)

    def on_dialog(dialog: Dialog) -> None:
        errors.append(dialog.message)
        dialog.dismiss()

    page.on("dialog", on_dialog)
    page.set_default_timeout(5000)
    page.goto(report.as_uri())
    expect(page.locator("h1")).to_have_text("demo 1.0")
    for width in (320, 390, 768, 1024, 1280):
        page.set_viewport_size({"width": width, "height": 830})
        if page.evaluate("document.documentElement.scrollWidth > window.innerWidth"):
            raise AssertionError(f"Horizontal page overflow at {width}px")
        page.locator("#chooser").click()
        if page.locator("dialog").evaluate("d => d.scrollWidth > d.clientWidth"):
            raise AssertionError(f"Horizontal dialog overflow at {width}px")
        page.get_by_role("button", name="Close release browser").click()
    expect(page.locator("#matrix tbody tr")).to_have_count(2)
    page.get_by_label("Differences only").uncheck()
    expect(page.locator("#matrix tbody tr")).to_have_count(4)
    expect(page.locator("#matrix")).to_contain_text("</script><script>alert(1)</script>")
    page.get_by_label("Target group").select_option("1")
    expect(page.locator("#impact")).to_contain_text("Windows")
    page.locator("#impact summary").focus()
    page.keyboard.press("Enter")
    expect(page.locator("#impact details[open]")).to_contain_text("win_amd64")
    page.get_by_title("Show files in G1").click()
    expect(page.locator("#files details")).to_have_count(1)
    page.get_by_label("Filter filenames").fill("win_amd64")
    expect(page.locator("#file-count")).to_have_text("0 / 2")
    page.get_by_role("combobox", name="Group", exact=True).select_option("")
    page.locator("#files summary").click()
    expect(page.locator("#files details[open]")).to_contain_text(
        first.groups[1].wheels[0].metadata_sha256
    )
    with page.expect_download() as result:
        page.get_by_role("button", name="Save JSON").click()
    saved = result.value.path()
    if json.loads(saved.read_text(encoding="utf-8")) != json.loads(json_report(first)):
        raise AssertionError("Downloaded report differs from CLI output")
    exercise_browser(page)
    expect(page.locator("#verdict")).to_contain_text("Declarations agree.")
    expect(page.locator("#filter")).to_be_hidden()
    expect(page.locator("#files details")).to_have_count(2)
    page.go_back()
    expect(page.locator("#verdict")).to_contain_text("Declarations differ.")
    # An embed or navigation throttle can prevent a hashchange event. The
    # selected release must be displayed even before the browser dispatches it.
    selected = page.evaluate(
        """() => {
          document.getElementById('chooser').click();
          document.querySelector('#release-list button:last-child').click();
          return document.querySelector('h1').textContent;
        }"""
    )
    if selected != "demo 1.1":
        raise AssertionError("Release selection depends on a browser navigation")
    expect(page.locator("#history-note")).to_be_hidden()
    expect(page).to_have_url(report.as_uri() + "#demo==1.1")
    page.evaluate(
        """() => {
          for (const index of [0, 1, 0]) {
            document.getElementById('chooser').click();
            document.getElementById('release-list').children[index].click();
          }
        }"""
    )
    expect(page.locator("h1")).to_have_text("demo 1.0")
    expect(page).to_have_url(report.as_uri() + "#demo==1.0")
    expect(page.locator("#history-note")).to_be_hidden()
    exercise_lock(page, root)
    single = root / "single.html"
    single.write_text(html_report([second]), encoding="utf-8")
    page.goto(single.as_uri())
    expect(page.locator("#chooser")).to_be_hidden()
    expect(page.locator("#lock-note")).to_be_hidden()
    expect(page.locator("#find-declaration")).to_be_hidden()
    expect(page.locator("h1")).to_have_text("demo 1.1")
    if errors:
        raise AssertionError(errors)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("browser", choices=["chrome", "chromium", "firefox", "webkit"])
    args = parser.parse_args()
    with TemporaryDirectory() as tmp, sync_playwright() as p:
        if args.browser == "chrome":
            browser = p.chromium.launch(channel="chrome")
        else:
            browser = getattr(p, args.browser).launch()
        try:
            exercise(browser, Path(tmp).resolve())
            print(f"Offline report passed on {args.browser} {browser.version}")
        finally:
            browser.close()


if __name__ == "__main__":
    main()
