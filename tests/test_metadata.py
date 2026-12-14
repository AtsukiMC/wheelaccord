"""Boundary cases for normalized wheel dependency declarations."""

from __future__ import annotations

import unittest

from packaging.requirements import Requirement
from packaging.version import Version

from wheelaccord.metadata import Declarations, parse_declarations
from wheelaccord.model import InputError


def declarations(*fields: str) -> Declarations:
    header = "Metadata-Version: 2.4\nName: demo\nVersion: 1.0\n"
    return parse_declarations((header + "\n".join(fields) + "\n\n").encode(), "demo", Version("1"))


class MetadataTests(unittest.TestCase):
    def test_arbitrary_equality_folds_case_without_normalizing_versions(self) -> None:
        def with_version(version: str) -> Declarations:
            return declarations(
                f"Requires-Python: ==={version}",
                f"Requires-Dist: lib==={version}",
            )

        original = with_version("v01.0+Build_7")
        self.assertEqual(original, with_version("V01.0+bUILD_7"))
        self.assertEqual(original.requires_python, "===v01.0+build_7")
        self.assertEqual(str(original.requires_dist[0]), "lib===v01.0+build_7")
        for other in ("01.0+build_7", "v1.0+build_7", "v01+build_7", "v01.0+build.7"):
            with self.subTest(other=other):
                different = with_version(other)
                self.assertNotEqual(original.requires_python, different.requires_python)
                self.assertNotEqual(original.requires_dist, different.requires_dist)

    def test_empty_arbitrary_version_is_invalid(self) -> None:
        for field in ("Requires-Python: ===", "Requires-Dist: pkg===", "Requires-Dist: pkg (===)"):
            with self.subTest(field=field), self.assertRaises(InputError):
                declarations(field)

    def test_empty_python_clauses_are_not_discarded(self) -> None:
        self.assertEqual(
            declarations("Requires-Python: >=3.10,\r\n  <4,\t"),
            declarations("Requires-Python: <4,>=3.10"),
        )
        for clause in (",>=3.10", ">=3.10,,<4", ">=3.10,  ,<4", ">=3.10,,"):
            with self.subTest(clause=clause), self.assertRaisesRegex(InputError, "Requires-Python"):
                declarations(f"Requires-Python: {clause}")

    def test_only_header_spaces_and_tabs_are_trimmed(self) -> None:
        self.assertEqual(
            declarations("Requires-Dist: \tlib \t"), declarations("Requires-Dist: lib")
        )
        for field in ("Requires-Dist: lib\v", "Provides-Extra: \x1ffast", "Requires-Python: >3\f"):
            with self.subTest(field=field), self.assertRaisesRegex(InputError, "non-printable"):
                declarations(field)

    def test_marker_literals_keep_quotes_and_literal_backslashes(self) -> None:
        for literal in ("""'linux"test'""", r'"a\\n"', r'"suffix\\"'):
            with self.subTest(literal=literal):
                dep = declarations(
                    f"Requires-Dist: pkg; platform_release == {literal}"
                ).requires_dist[0]
                self.assertEqual(Requirement(str(dep)).marker, dep.marker)
        with self.assertRaises(InputError):
            declarations(r'Requires-Dist: pkg; platform_release == "a\n"')

    def test_require_one_literal_and_one_metadata_variable_per_comparison(self) -> None:
        for marker in (
            "sys_platform in extras",
            "sys_platform == os_name",
            "'linux' == 'sys_platform'",
            "'test' not in dependency_groups",
            "os_name == 'nt' or ('a' in extras and sys_platform == 'win32')",
        ):
            with self.subTest(marker=marker), self.assertRaisesRegex(InputError, "Requires-Dist"):
                declarations(f"Requires-Dist: pkg; {marker}")
        for marker in (
            "'nt' == os_name",
            "os_name not in 'extras' and (sys_platform in 'dependency_groups' or extra == 'or')",
            """platform_release == 'a" and os_name in extras'""",
        ):
            with self.subTest(marker=marker):
                declarations(f"Requires-Dist: pkg; {marker}")

    def test_redacted_direct_reference_with_marker_has_a_delimiter(self) -> None:
        dep = declarations(
            "Requires-Dist: pkg @ https://example.org/private ; sys_platform == 'darwin'"
        ).requires_dist[0]
        self.assertNotIn("private", str(dep))
        self.assertEqual(Requirement(str(dep)).marker, dep.marker)
