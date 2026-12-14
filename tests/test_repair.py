"""Conservative local wheel fixes and byte-preserving project copies."""

from __future__ import annotations

import os
import re
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from packaging.requirements import Requirement

from wheelaccord.compare import Report, compare
from wheelaccord.model import Artifact, InputError
from wheelaccord.repair import repair

LINUX = "py3-none-manylinux_2_17_x86_64"
WIN = "py3-none-win_amd64"
MAC = "py3-none-macosx_11_0_universal2"
HEADER = '[project]\nname = "wa-kernel"\nversion = "1.0"\n'
PROJECT = HEADER + 'dependencies = ["wa-linux-addon==1.0"]\n'


def wheel(tag: str, *requires: str, headers: str = "") -> Artifact:
    data = "Metadata-Version: 2.3\nName: wa-kernel\nVersion: 1.0\n" + headers
    data += "".join(f"Requires-Dist: {value}\n" for value in requires) + "\n"
    return Artifact(f"wa_kernel-1.0-{tag}.whl", data.encode())


def broken() -> Report:
    return compare([wheel(LINUX, "wa-linux-addon==1.0"), wheel(WIN, "wa-win-addon==1.0")])


def active(dependencies: list[str], system: str) -> set[str]:
    names = set()
    for text in dependencies:
        req = Requirement(text)
        if req.marker is None or req.marker.evaluate({"sys_platform": system}):
            names.add(req.name)
    return names


class ProposalTests(unittest.TestCase):
    def test_broken_kernel_becomes_one_declaration_set_with_the_right_addon(self) -> None:
        result = repair(broken())
        self.assertIn("# Dry run.", result)
        self.assertIn("# Rebuild every wheel", result)
        self.assertIn("[project]\ndependencies = [", result)
        self.assertIn("linux, win32", result)
        dependencies = re.findall(r'^    "(.+)",$', result, re.MULTILINE)
        self.assertEqual(
            dependencies,
            [
                "wa-linux-addon==1; sys_platform == 'linux'",
                "wa-win-addon==1; sys_platform == 'win32'",
            ],
        )
        self.assertEqual(active(dependencies, "linux"), {"wa-linux-addon"})
        self.assertEqual(active(dependencies, "win32"), {"wa-win-addon"})
        self.assertEqual(active(dependencies, "darwin"), set())
        rebuilt = compare([wheel(LINUX, *dependencies), wheel(WIN, *dependencies)])
        self.assertEqual(rebuilt.status, "agree")
        if sys.version_info >= (3, 11):
            import tomllib

            self.assertEqual(tomllib.loads(result), {"project": {"dependencies": dependencies}})

    def test_shared_subset_and_compressed_tags_are_deterministic(self) -> None:
        linux = "py3-none-manylinux2014_x86_64.manylinux_2_17_x86_64"
        inputs = [
            wheel(linux, "common[fast]>=1.0", "posix_pkg~=2.0"),
            wheel("py3-none-musllinux_1_2_aarch64", "common[fast]>=1", "posix-pkg~=2.0"),
            wheel(MAC, "Common[Fast]>=1", "posix-pkg~=2.0", "darwin-addon"),
            wheel(WIN, "common[fast]>=1", "windows"),
        ]
        result = repair(compare(inputs))
        self.assertEqual(result, repair(compare(reversed(inputs))))
        dependencies = re.findall(r'^    "(.+)",$', result, re.MULTILINE)
        self.assertIn("common[fast]>=1", dependencies)
        self.assertIn(
            "posix-pkg~=2.0; sys_platform == 'darwin' or sys_platform == 'linux'", dependencies
        )
        for name, expected in {
            "darwin": {"common", "darwin-addon", "posix-pkg"},
            "linux": {"common", "posix-pkg"},
            "win32": {"common", "windows"},
            "freebsd": {"common"},
        }.items():
            with self.subTest(name=name):
                self.assertEqual(active(dependencies, name), expected)

    def test_matching_arm_and_abi3_tags(self) -> None:
        inputs = [
            wheel("cp311-abi3-linux_aarch64", "linux-addon"),
            wheel("cp311-abi3-win_arm64"),
            wheel("cp311-abi3-macosx_11_0_arm64"),
        ]
        self.assertIn("linux-addon; sys_platform == 'linux'", repair(compare(inputs)))

    def test_only_differing_local_wheels_are_eligible(self) -> None:
        for report in (compare([wheel(LINUX), wheel(WIN)]), replace(broken(), source="pypi")):
            with self.assertRaisesRegex(InputError, "differing local wheels"):
                repair(report)

    def test_requires_an_unambiguous_and_shared_target(self) -> None:
        for left, right, message in [
            ("py3-none-any", WIN, "supported OS"),
            ("py3-none-manylinux_other_x86_64", WIN, "supported OS"),
            ("py3-none-ios_13_0_arm64_iphoneos", WIN, "supported OS"),
            ("py3-none-win_amd64.linux_x86_64", WIN, "multiple operating systems"),
            ("pp310-pypy310_pp73-linux_x86_64", WIN, "Unsupported Python"),
            ("py3-abi3-linux_x86_64", WIN, "Unsupported Python"),
            ("cp311-cp312-linux_x86_64", WIN, "Unsupported Python"),
            ("cp311-cp311-linux_x86_64", "cp312-cp312-win_amd64", "shared Python"),
            ("cp312-abi3-linux_x86_64", "cp312-cp312-win_amd64", "shared Python"),
            ("py3-none-linux_aarch64", WIN, "CPU architecture"),
            (LINUX, "py3-none-musllinux_1_2_x86_64", "linux disagree"),
            (MAC, "py3-none-macosx_11_0_arm64", "darwin disagree"),
        ]:
            with self.subTest(left=left, right=right), self.assertRaisesRegex(InputError, message):
                repair(compare([wheel(left, "first"), wheel(right)]))

    def test_existing_constraints_that_cannot_be_inferred_from_os(self) -> None:
        url = "secret @ https://user:password@example.invalid/secret"
        for left, right, message in [
            (wheel(LINUX, "a", headers="Provides-Extra: ui\n"), wheel(WIN), "Provides-Extra"),
            (wheel(LINUX, headers="Requires-Python: >=3.10\n"), wheel(WIN), "Requires-Python"),
            (wheel(LINUX, "foo==1"), wheel(WIN, "Foo==2"), "Conflicting version"),
            (wheel(LINUX, "foo[bar]"), wheel(WIN, "foo"), "requested extras"),
            (wheel(LINUX, "foo>=1", "foo<3"), wheel(WIN), "Conflicting version"),
            (wheel(LINUX, "foo===1.0"), wheel(WIN), "Arbitrary equality"),
            (wheel(LINUX, "wa.kernel>=1"), wheel(WIN), "project itself"),
            (wheel(LINUX, "a; python_version >= '3.10'"), wheel(WIN), "Existing markers"),
            (wheel(LINUX, url), wheel(WIN, url, "b"), "URL"),
        ]:
            with self.subTest(message=message), self.assertRaisesRegex(InputError, message) as exc:
                repair(compare([left, right]))
            self.assertNotIn("password", str(exc.exception))

    def test_generated_markers_must_fit_wheel_metadata_limits(self) -> None:
        report = broken()
        with (
            patch("wheelaccord.metadata._MAX_FIELD_LENGTH", 32),
            self.assertRaisesRegex(InputError, "oversized"),
        ):
            repair(report)

    def test_copy_is_explicit_and_requires_python_311(self) -> None:
        report = broken()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "pyproject.toml"
            output = path.with_name("copy.toml")
            path.write_text(PROJECT, encoding="utf-8")
            for options in ({"project": path}, {"output": output}):
                with self.assertRaisesRegex(InputError, "together"):
                    repair(report, **options)
            with patch("sys.version_info", (3, 10)):
                self.assertIn("# Dry run", repair(report))
                with self.assertRaisesRegex(InputError, "Python 3.11"):
                    repair(report, project=path, output=output)
            self.assertFalse(output.exists())


@unittest.skipUnless(sys.version_info >= (3, 11), "project copies require tomllib")
class CopyTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.source = Path(temporary.name) / "pyproject.toml"
        self.output = self.source.with_name("review.toml")
        self.report = broken()

    def copy(self, text: str) -> str:
        original = text.encode()
        self.source.write_bytes(original)
        result = repair(self.report, project=self.source, output=self.output)
        self.assertIn(str(self.output.name), result)
        self.assertEqual(self.source.read_bytes(), original)
        self.assertNotIn("Dry run", result)
        self.assertNotIn("private-value", result)
        if os.name == "posix":
            self.assertEqual(self.output.stat().st_mode & 0o077, 0)
        return self.output.read_bytes().decode()

    def assert_refused(self, source: str | bytes, message: str) -> None:
        original = source.encode() if isinstance(source, str) else source
        self.source.write_bytes(original)
        with self.assertRaisesRegex(InputError, message) as exc:
            repair(self.report, project=self.source, output=self.output)
        self.assertNotIn("private-value", str(exc.exception))
        self.assertEqual(self.source.read_bytes(), original)
        self.assertFalse(self.output.exists())

    def test_source_spelling_line_endings_and_unrelated_sections_are_intact(self) -> None:
        before = (
            '[build-system]\nrequires = ["hatchling"]\n\n'
            '[project]  # header\nname="WA_Kernel"\nversion="1.0.0"\ndynamic=["description"]\n'
            '# Dependency notes\ndependencies  = [ "wa.Linux-addon==1.0" ] # retain\n'
            '[tool.private]\nvalue="private-value"\ndependencies=["untouched"]'
        ).replace("\n", "\r\n")
        expected = before.replace(
            '"wa.Linux-addon==1.0"',
            "\"wa.Linux-addon==1.0; sys_platform == 'linux'\", \"wa-win-addon==1; sys_platform == 'win32'\"",
        )
        self.assertEqual(self.copy(before), expected)

    def test_multiline_trailing_comma_and_requested_extras(self) -> None:
        headers = "Requires-Python: >=3.10\n"
        self.report = compare(
            [
                wheel(LINUX, "a[Extra_x]>=1.0", "posix", headers=headers),
                wheel(WIN, "windows", "a[extra-x]>=1", headers=headers),
            ]
        )
        before = (
            HEADER
            + """requires-python = '>=3.10.0'
dependencies = [
  'windows',
  "a[Extra_X]>=1.0",
] # retained
"""
        )
        expected = before.replace("'windows'", """'windows; sys_platform == "win32"'""").replace(
            "] # retained",
            """  "posix; sys_platform == 'linux'",
] # retained""",
        )
        self.assertEqual(self.copy(before), expected)

    def test_single_quotes_and_a_group_that_already_contains_the_union(self) -> None:
        self.report = compare([wheel(LINUX, "base", "addon"), wheel(WIN, "base")])
        before = HEADER + "dependencies = ['base','addon']"
        expected = before.replace("'addon'", """'addon; sys_platform == "linux"'""")
        self.assertEqual(self.copy(before), expected)

    def test_empty_arrays_can_match_one_group(self) -> None:
        self.report = compare([wheel(LINUX), wheel(WIN, "addon")])
        for array, expected in [
            ("[]", """["addon; sys_platform == 'win32'"]"""),
            ("[\r\n]", "[\r\n    \"addon; sys_platform == 'win32'\",\r\n]"),
        ]:
            with self.subTest(array=array):
                prefix = HEADER + "dependencies = "
                self.assertEqual(self.copy(prefix + array), prefix + expected)
                self.output.unlink()

    def test_never_overwrites_or_follows_a_destination_symlink(self) -> None:
        data = PROJECT.encode()
        self.source.write_bytes(data)
        self.output.write_bytes(b"existing")
        for path in (self.source, self.output):
            with self.assertRaisesRegex(InputError, "already exists"):
                repair(self.report, project=self.source, output=path)
        self.assertEqual(self.source.read_bytes(), data)
        self.assertEqual(self.output.read_bytes(), b"existing")
        if os.name == "posix":
            self.output.unlink()
            missing = self.source.with_name("missing.toml")
            self.output.symlink_to(missing)
            with self.assertRaisesRegex(InputError, "already exists"):
                repair(self.report, project=self.source, output=self.output)
            self.assertFalse(missing.exists())

    def test_unreadable_or_malformed_source(self) -> None:
        with self.assertRaisesRegex(InputError, "regular"):
            repair(self.report, project=self.source.parent, output=self.output)
        self.assert_refused(b"\xff", "UTF-8")
        self.assert_refused('private-value = "unterminated', "Invalid TOML")
        self.assert_refused("[tool.project]\n", "project.*table")
        with patch("wheelaccord.repair._MAX_PROJECT_BYTES", 16):
            self.assert_refused(PROJECT, "exceeds")
        with patch("wheelaccord.repair._MAX_PROJECT_BYTES", len(PROJECT)):
            self.assert_refused(PROJECT, "would exceed")

    def test_project_identity_and_static_declarations_have_to_match(self) -> None:
        for text, message in [
            (PROJECT.replace("wa-kernel", "other"), "name and version"),
            (PROJECT.replace('version = "1.0"', "version = 1"), "name and version"),
            (PROJECT.replace('version = "1.0"', 'version = "2.0"'), "name and version"),
            (PROJECT + 'dynamic = "dependencies"', "field names"),
            (PROJECT + 'dynamic = ["dependencies"]', "dynamic"),
            (PROJECT + 'dynamic = ["version"]', "dynamic"),
            (PROJECT + 'optional-dependencies = {fast = ["foo"]}', "optional"),
            (PROJECT + "requires-python = 312", "plain string"),
            (PROJECT + 'requires-python = ">=3.12"', "requires-python"),
            (HEADER, "static project.dependencies"),
            (HEADER + "dependencies = [false]", "plain strings"),
            (HEADER + 'dependencies = ["x\\nRequires-Dist: y"]', "plain strings"),
            (HEADER + 'dependencies = ["another"]', "one wheel group"),
            (HEADER + 'dependencies = ["wa-linux-addon==1", "wa-win-addon==1"]', "one wheel group"),
            (HEADER + 'dependencies = ["wa-linux-addon==1", "WA_Linux_Addon==1.0"]', "duplicates"),
            (
                HEADER + 'dependencies = ["bar @ https://example.invalid/private-value"]',
                "one wheel group",
            ),
        ]:
            with self.subTest(message=message, text=text):
                self.assert_refused(text, message)

    def test_unsupported_toml_layout_is_never_reformatted(self) -> None:
        for value in [
            '["wa-linux-addon==1.0",  # first addon\n]',
            '[ # keep me\n "wa-linux-addon==1.0"]',
            '["wa-linux\\u002daddon==1.0"]',
            '["""wa-linux-addon==1.0"""]',
        ]:
            with self.subTest(value=value):
                self.assert_refused(HEADER + "dependencies = " + value, "plain dependencies")
        self.assert_refused(
            PROJECT.replace("dependencies =", '"dependencies" ='), "plain dependencies"
        )

    def test_duplicate_requirements_cannot_collapse_to_a_smaller_matching_group(self) -> None:
        self.report = compare([wheel(LINUX, "dep==1", "other"), wheel(WIN, "dep==1")])
        self.assert_refused(HEADER + 'dependencies = ["dep==1", "DEP==1.0"]', "duplicates")

    def test_a_fake_table_inside_a_multiline_string_cannot_redirect_the_edit(self) -> None:
        embedded = 'notice = """\n' + PROJECT + '"""\n'
        self.assert_refused(embedded + PROJECT, "plain dependencies")

    def test_repeating_deep_indentation_is_bounded(self) -> None:
        self.report = compare([wheel(LINUX, "a"), wheel(WIN, "w", "x", "y", "z")])
        text = HEADER + "dependencies = [\n" + " " * 64 + '"a",\n]'
        with patch("wheelaccord.repair._MAX_PROJECT_BYTES", len(text)):
            self.assert_refused(text, "Indentation")
