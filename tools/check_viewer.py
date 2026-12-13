"""Exercise the standalone viewer offline, including controls and JSON export."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import Browser, Dialog, expect, sync_playwright

from wheelaccord.compare import Report, compare
from wheelaccord.model import Artifact
from wheelaccord.render import html_report, json_report


def sample(version: str, *, fixed: bool) -> Report:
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
        artifacts.append(Artifact(name, text.encode()))
    return compare(artifacts)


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
    page.get_by_role("combobox", name="Release", exact=True).select_option("demo==1.1")
    expect(page.locator("#verdict")).to_contain_text("Declarations agree.")
    expect(page.locator("#filter")).to_be_hidden()
    expect(page.locator("#files details")).to_have_count(2)
    page.go_back()
    expect(page.locator("#verdict")).to_contain_text("Declarations differ.")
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
