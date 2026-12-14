"""Exercise the wheel finder in an offline browser with synthetic or release data."""

from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from playwright.sync_api import Browser, Page, expect, sync_playwright

from wheelaccord.bundle import snapshot
from wheelaccord.render import standalone_html


def fixture(root: Path) -> Path:
    """Give the UI a tiny, deterministic subset of the release's example pins."""
    source = root / "index"
    source.mkdir()
    pins = {
        "numpy": [
            "1.26.4-cp312-cp312-win_amd64",
            "2.1.0-cp313-cp313-win_amd64",
            "2.1.0-cp315-cp315-manylinux_2_17_aarch64",
        ],
        "pandas": ["2.2.3-py3-none-any"],
        "requests": ["2.34.2-py3-none-any"],
        "scipy": ["1.13.1-py3-none-any"],
        "six": ["1.16.0-py3-none-any"],
    }
    for name, tags in pins.items():
        doc = {
            "name": name,
            "meta": {"api-version": "1.1"},
            "files": [{"filename": f"{name}-{tag}.whl"} for tag in tags],
        }
        (source / f"{name}.json").write_bytes(json.dumps(doc).encode())
    path = root / "finder.html"
    path.write_bytes(standalone_html(snapshot(source, date(2026, 12, 13)), finder=True).encode())
    return path


def download(page: Page, selector: str, root: Path, expected: str) -> bytes:
    with page.expect_download(timeout=5000) as info:
        page.locator(selector).click()
    target = root / expected
    if info.value.suggested_filename != expected:
        raise AssertionError(info.value.suggested_filename)
    info.value.save_as(target)
    return target.read_bytes()


def layouts(page: Page) -> None:
    for lang in ("en", "ja"):
        page.locator("#" + lang).click()
        expect(page.locator("html")).to_have_attribute("lang", lang)
        for width in (320, 390, 560, 561, 768, 850, 851, 1024, 1280):
            page.set_viewport_size({"width": width, "height": 840})
            extents = page.evaluate(
                """() => [document.documentElement.scrollWidth,
                 ...Array.from(document.querySelectorAll('#matrix button, #rows td'),
                                n => Math.ceil(n.getBoundingClientRect().right))]"""
            )
            if max(extents) > width:
                raise AssertionError(f"{lang} overflow at width {width}: {max(extents)}")
    page.locator("#en").click()


def exercise_file(page: Page, root: Path) -> None:
    original = (
        "\ufeff# 日本語\r\n NumPy[extra] == 1.26.4 # keep 1.26.4\r\nrequests==2.34.2".encode()
    )
    source = root / "requirements.txt"
    source.write_bytes(original)
    page.locator("#file").set_input_files(source)
    expect(page.locator("#rows tr")).to_have_count(2)
    expect(page.locator("#save")).to_be_disabled()
    expect(page.locator("#changes")).to_contain_text("Major version change")
    page.locator(".change input").check()
    expect(page.locator("#save")).to_be_enabled()
    data = download(page, "#save", root, "requirements.review.txt")
    if source.read_bytes() != original or data != original.replace(b"== 1.26.4", b"== 2.1.0"):
        raise AssertionError("Version edits did not preserve bytes")
    page.locator("#python").select_option("3.12")
    expect(page.locator("#review")).to_be_hidden()
    page.locator("#python").select_option("3.13")
    expect(page.locator("#save")).to_be_disabled()
    page.locator(".change input").check()
    page.locator("#input").fill("numpy==1.26.4\nrequests==2.34.2")
    expect(page.locator("#save")).to_be_disabled()
    for content in (b"\xff", b"1" * (256 * 1024 + 1)):
        page.locator("#file").set_input_files(
            {"name": "malformed.txt", "mimeType": "text/plain", "buffer": content}
        )
        expect(page.locator("#file-error")).to_be_visible()
        expect(page.locator("#results")).to_be_hidden()


def exercise_mixed(page: Page, root: Path) -> None:
    text = page.locator("#input")
    text.fill("numpy[extra] >= 1.26.4, < 2  # keep\nrequests\n-c private.txt")
    expect(page.locator("#verdict")).to_have_attribute("data-state", "unknown")
    expect(page.locator("#rows tr")).to_have_count(2)
    expect(page.locator("#warnings")).to_contain_text("Line 3")
    expect(page.locator("#rows td.no.current")).to_have_count(1)
    expect(page.locator("#change")).to_be_hidden()
    expect(page.locator("#save")).to_be_hidden()
    page.locator("#python").select_option("3.12")
    expect(page.locator("#rows td.yes.current")).to_have_count(2)
    expect(page.locator("#rows th").first).to_contain_text("→ 1.26.4")
    page.locator("#ja").click()
    expect(page.locator("#warnings")).to_contain_text("3 行目")
    page.locator("#en").click()
    report = download(page, "#report", root, "wheelaccord-summary.txt")
    if b"private" in report or b"Line 3" not in report or b"1.26.4" not in report:
        raise AssertionError("Partial report omitted the warning or included a path")
    page.locator("#python").select_option("3.13")
    text.fill("numpy==1.26.4\n-r another-file")
    expect(page.locator("#save")).to_be_hidden()
    expect(page.locator("#rows tr")).to_have_count(1)
    text.fill("requests\nnumpy \\\n pandas\nprivate @ https://secret.invalid\nsix; extra=='t'")
    expect(page.locator("#rows tr")).to_have_count(1)
    expect(page.locator("#warnings")).not_to_contain_text("secret")
    for spec in ("~=2.1.0,<=2.1.0", ">1.9,<=2.1", ">=1.26.4,!=1.26.4,<=2.1"):
        text.fill("numpy" + spec)
        expect(page.locator("#warnings")).to_be_hidden()
        expect(page.locator("#rows th")).to_contain_text("→ 2.1.0")
    for spec in (">=2.1.0,<2.1", ">=1!1", "==1.26.4,!=1.26.4"):
        text.fill("numpy" + spec)
        expect(page.locator("#rows td.unsure")).to_have_count(8)
    text.fill("numpy>=1.26.4,<2")
    expect(page.locator("#change")).to_be_visible()
    expect(page.locator("#save")).to_be_hidden()


def exercise_errors(page: Page, root: Path) -> None:
    text = page.locator("#input")
    log = (
        "Looking in indexes: https://user:secret@example.org/simple\n"
        "ERROR: Could not find a version that satisfies the requirement numpy==1.26.4 "
        "(from versions: none)\nERROR: No matching distribution found for numpy==1.26.4"
    )
    text.fill(log)
    expect(page.locator("#input-note")).to_contain_text("pip")
    expect(page.locator("#verdict")).to_have_attribute("data-state", "missing")
    expect(page.locator("#save")).to_be_hidden()
    content = download(page, "#report", root, "wheelaccord-summary.txt")
    if b"numpy==2.1.0" not in content or b"secret" in content:
        raise AssertionError("Summary omitted alternative or exposed the pasted log")
    for bad in (
        "numpy==1.26.4\n" + log,
        "numpy==1.26.4 \\\n    --hash=sha256:secret",
        "# coding: latin-1\nnumpy==1.26.4",
        'numpy==1.26.4; sys_platform=="win32"',
        "numpy==1.26.4\nNumPy==2.1.0",
        "numpy==1.*",
        "requests[invalid--]==2.34.2",
        "demo @ https://secret@example.org/x",
        "pkg==1.0rc1",
        "pkg==1+local",
        "pkg==1#not-a-comment",
        "<img src='/secret' onerror='alert(99)'>",
        "\n".join(f"project-{i}==1" for i in range(201)),
    ):
        text.fill(bad)
        expect(page.locator("#verdict")).to_have_attribute("data-state", "error")
        expect(page.locator("#results")).to_be_hidden()
        expect(page.locator("#message")).not_to_contain_text("secret")
    text.fill("constructor\nnumpy==0.0.0.19752\nnumpy-fictitious")
    expect(page.locator("#rows td.unsure")).to_have_count(24)
    expect(page.locator("#change")).to_be_hidden()
    expect(page.locator("#save")).to_be_hidden()


def exercise(browser: Browser, root: Path, file: Path | None) -> None:
    path = fixture(root) if file is None else file.resolve()
    snapshot_data: dict[str, Any] = json.loads(
        path.read_text(encoding="utf-8").partition('id="data">')[2].partition("</script>")[0]
    )
    page = browser.new_page(offline=True, locale="ja-JP")
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
    page.on(
        "request", lambda r: errors.append(r.url) if r.url.startswith(("https:", "http:")) else None
    )
    page.set_default_timeout(4000)
    page.goto(path.as_uri())
    expect(page.locator("html")).to_have_attribute("lang", "ja")
    expect(page.locator("#verdict")).to_contain_text("1 件")
    layouts(page)
    expect(page.locator("#verdict")).to_have_attribute("data-state", "missing")
    expect(page.locator("#rows td.no.current")).to_have_count(1)
    page.locator("#change").click()
    expect(page.locator("#python")).to_have_value("3.12")
    expect(page.locator("#verdict")).to_have_attribute("data-state", "ok")
    expect(page.locator("#columns button[aria-pressed=true]")).to_be_focused()
    page.keyboard.press("Tab")
    page.keyboard.press("Enter")
    expect(page.locator("#python")).to_have_value("3.13")
    exercise_file(page, root)
    exercise_mixed(page, root)
    exercise_errors(page, root)
    page.locator("#clear").click()
    expect(page.locator("#input")).to_be_focused()
    expect(page.locator("#verdict")).to_have_attribute("data-state", "empty")
    page.locator("#browse").click()
    expect(page.locator("#search")).to_be_focused()
    page.locator("#search").fill("NumPy")
    page.locator("#matches button").first.click()
    expect(page.locator("#input")).to_have_value(
        "numpy==" + snapshot_data["projects"]["numpy"][-1][0]
    )
    page.locator("#input").fill("numpy==01.26.04.0\npandas\nrequests\nscipy\nsix")
    expect(page.locator("#rows tr")).to_have_count(5)
    page.locator("#missing-only").check()
    expect(page.locator("#rows tr")).to_have_count(1)
    expect(page.locator("#rows th code")).to_have_text("numpy")
    expect(page.locator("#save")).to_be_hidden()
    page.locator("#input").fill("numpy==2.1.0")
    versions = snapshot_data["projects"]["numpy"]
    mask = dict(versions)["2.1.0"]
    for target_index, target in enumerate(snapshot_data["targets"]):
        page.locator("#platform").select_option(target)
        classes = page.locator("#rows td").evaluate_all(
            "cells => cells.map(c => c.classList.contains('yes'))"
        )
        expected = [bool(mask & (1 << (target_index * 8 + i))) for i in range(8)]
        if classes != expected:
            raise AssertionError(f"Wrong mask for {target}: {classes} vs {expected}")
    page.emulate_media(color_scheme="dark")
    page.locator("#example").click()
    page.locator("#ja").click()
    expect(page.locator("#rows tr")).to_have_count(3)
    if errors:
        raise AssertionError(errors)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("browser", choices=["chrome", "chromium", "firefox", "webkit"])
    parser.add_argument("file", type=Path, nargs="?", help="also test against a release HTML file")
    args = parser.parse_args()
    with TemporaryDirectory() as tmp, sync_playwright() as playwright:
        if args.browser == "chrome":
            browser = playwright.chromium.launch(channel="chrome")
        else:
            browser = getattr(playwright, args.browser).launch()
        try:
            exercise(browser, Path(tmp).resolve(), args.file)
            print(f"Offline finder passed on {args.browser} {browser.version}")
        finally:
            browser.close()


if __name__ == "__main__":
    main()
