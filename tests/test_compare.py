"""Public comparison behavior: group membership, context and input failures."""

from __future__ import annotations

import hashlib
import unittest
from itertools import permutations
from unittest.mock import patch

from wheelaccord.compare import Difference, compare
from wheelaccord.model import Artifact, InputError, parse_filename
from wheelaccord.render import json_report

HEADER = "Metadata-Version: 2.4\nName: Demo.Pkg\nVersion: 1.0\n"
LINUX = "cp312-cp312-manylinux_2_28_x86_64"
WINDOWS = "cp312-cp312-win_amd64"
MAC = "cp312-cp312-macosx_11_0_arm64"


def artifact(tag: str, *fields: str) -> Artifact:
    text = HEADER + "\n".join(fields) + "\n\n"
    return Artifact(f"demo_pkg-1.0-{tag}.whl", text.encode())


class ComparisonTests(unittest.TestCase):
    def test_equal_with_reordered_fields_spelling_and_folding(self) -> None:
        left = artifact(
            LINUX,
            "Provides-Extra: Fast_Lane",
            "Requires-Python: >=3.10.0, <4.0",
            "Requires-Dist: Z[tests,Extra_X] (>=1,!=v1.02.*) ;\n extra == 'FAST.lane'",
            "Requires-Dist: Example_Pkg==2.0",
            "License: MIT",
        )
        right = artifact(
            WINDOWS,
            "requires-dist: example-pkg==2",
            "Requires-Dist: z[EXTRA.X,TESTS]!=1.2.*,>=1.0; extra=='fast-lane'",
            "Requires-Dist: example.pkg==2.0.0",
            "Provides-Extra: fast-lane",
            "Requires-Python: <4,>=3.10",
            "Summary: A different description\n\nRequires-Dist: ignored-body",
        )
        report = compare([left, right])
        self.assertEqual(report.status, "agree")
        self.assertEqual(report.project, "demo-pkg")
        self.assertEqual(report.version, "1.0")
        self.assertEqual(report.differences, ())
        self.assertEqual(report.examples, ())
        self.assertEqual(report.groups[0].requires_python, "<4,>=3.10")
        self.assertEqual(
            report.groups[0].requires_dist,
            ("example-pkg==2", 'z[extra-x,tests]!=1.2.*,>=1; extra == "fast-lane"'),
        )
        self.assertEqual(len({w.metadata_sha256 for w in report.groups[0].wheels}), 2)

    def test_preserve_meaningful_specifier_precision(self) -> None:
        for a, b in [
            ("~=1.2", "~=1.2.0"),
            ("==1.*", "==1.0.*"),
            ("!=1.2.*", "!=1.2.0.*"),
            ("===1.0", "===1"),
            ("==1.0+cpu", "==1.0+metal"),
        ]:
            with self.subTest(a=a, b=b):
                left = artifact(LINUX, "Requires-Dist: package" + a)
                right = artifact(WINDOWS, "Requires-Dist: package" + b)
                report = compare([left, right])
                self.assertEqual(report.status, "differ")
                self.assertEqual(len(report.differences), 2)
                self.assertEqual(len(report.examples), 2)

    def test_majority_is_first_output_independent_of_input_order(self) -> None:
        a = artifact(LINUX, "Requires-Dist: base")
        b = artifact(WINDOWS, "Requires-Dist: base", "Provides-Extra: speed")
        c = artifact(MAC, "Requires-Dist: base", "Provides-Extra: speed")
        results = {json_report(compare(items)) for items in permutations((a, b, c))}
        self.assertEqual(len(results), 1)
        report = compare([a, b, c])
        self.assertEqual([w.filename for w in report.groups[0].wheels], [c.filename, b.filename])
        self.assertEqual(report.differences, (Difference("Provides-Extra", "speed", ("G1",)),))
        self.assertEqual(report.examples[0].environment["extra"], "speed")
        self.assertFalse(report.examples[0].other_declares_extra)

    def test_groups_have_no_privileged_reference(self) -> None:
        common = "Requires-Dist: base"
        feature = "Requires-Dist: shared"
        a = artifact(LINUX, common, feature)
        b = artifact(MAC, common, feature, "Requires-Dist: mac")
        c = artifact(WINDOWS, common, "Requires-Dist: win")
        report = compare([a, b, c])
        self.assertIn(Difference("Requires-Dist", "shared", ("G1", "G2")), report.differences)
        self.assertEqual(len(report.groups), 3)
        self.assertEqual(len(report.differences), 3)
        self.assertEqual(report.wheel_count, 3)

    def test_examples_use_target_platform_and_full_base_plus_extra(self) -> None:
        base = "Requires-Dist: common; extra == ''"
        a = artifact(
            LINUX,
            "Provides-Extra: CUDA_12",
            base,
            "Requires-Dist: common; extra == 'cuda-12'",
            "Requires-Dist: gpu; sys_platform=='linux' and extra == 'cuda-12'",
        )
        b = artifact(MAC, base)
        with patch("packaging.markers.default_environment", return_value={}):
            report = compare([a, b])
        self.assertEqual(len(report.examples), 1)
        example = report.examples[0]
        self.assertEqual(example.wheel, a.filename)
        self.assertEqual(example.environment["sys_platform"], "linux")
        self.assertEqual(example.environment["extra"], "cuda-12")
        self.assertEqual(example.target_only, ("gpu",))
        self.assertEqual(example.other_only, ())
        self.assertFalse(example.other_declares_extra)

    def test_requires_python_is_a_separate_constraint(self) -> None:
        left = artifact(LINUX, "Requires-Python: >=3.13")
        right = artifact(WINDOWS)
        report = compare([left, right])
        self.assertEqual(report.differences[0].field, "Requires-Python")
        self.assertEqual(len(report.examples), 1)
        self.assertEqual(report.examples[0].wheel, right.filename)
        self.assertFalse(report.examples[0].other_accepts_python)

    def test_arbitrary_equality_does_not_trigger_integer_conversion_in_examples(self) -> None:
        # The right hand side of === is opaque, even when it looks numeric.
        for expression in ("===", ">=3,==="):
            with self.subTest(expression=expression):
                left = artifact(LINUX, "Requires-Python: " + expression + "1" * 5000)
                report = compare([left, artifact(WINDOWS)])
                self.assertEqual(report.status, "differ")
                self.assertEqual(len(report.examples), 1)
                self.assertFalse(report.examples[0].other_accepts_python)

    def test_insufficient_input_identifies_the_release(self) -> None:
        with self.assertRaisesRegex(InputError, r"demo-pkg==1\.0.*only one"):
            compare([artifact(LINUX)])

    def test_compressed_tags_universal2_and_abi3_probe(self) -> None:
        a = artifact(
            "cp38-abi3-macosx_11_0_universal2",
            "Requires-Python: >=3.13",
            "Requires-Dist: example; platform_machine == 'x86_64'",
        )
        b = artifact("cp312-cp312-win_arm64", "Requires-Python: >=3.13")
        result = compare([a, b])
        self.assertEqual(len(result.examples), 1)
        self.assertEqual(result.examples[0].environment["python_version"], "3.13")
        self.assertEqual(result.examples[0].environment["platform_machine"], "x86_64")
        self.assertEqual(result.examples[0].target_only, ("example",))

        any_wheel = artifact(
            "py2.py3-none-any",
            "Requires-Python: >=3.13",
            "Requires-Dist: win; sys_platform == 'win32'",
        )
        other = artifact("py3-none-any", "Requires-Python: >=3.13")
        result = compare([other, any_wheel])
        self.assertEqual(len(result.examples), 2)
        for example in result.examples:
            self.assertEqual(example.environment["sys_platform"], "win32")

    def test_no_observed_marker_change_is_still_a_declaration_difference(self) -> None:
        a = artifact(LINUX, "Requires-Dist: dep; os_name == 'nt' and python_version >= '3.10'")
        b = artifact(WINDOWS, "Requires-Dist: dep; python_version >= '3.10' and os_name == 'nt'")
        result = compare([a, b])
        self.assertEqual(result.status, "differ")
        self.assertEqual(result.examples, ())

    def test_implicit_python_floor_is_a_difference_even_with_no_sample_change(self) -> None:
        left = artifact(
            "py3-none-manylinux2014_aarch64.manylinux_2_17_aarch64", "Requires-Python: >=3.0"
        )
        right = artifact("py3-none-win_arm64")
        report = compare([left, right])
        self.assertEqual(report.status, "differ")
        self.assertEqual(report.differences, (Difference("Requires-Python", ">=3", ("G1",)),))
        self.assertEqual(report.examples, ())

    def test_unknown_platforms_and_pypy_have_no_invented_examples(self) -> None:
        for tag in [
            "pp310-pypy310_pp73-win32",
            "cp311-none-macosx_12_0_fat32",
            "cp311-cp311-linux_mips",
            "cp311-none-unknown",
        ]:
            with self.subTest(tag=tag):
                left = artifact(tag)
                right = artifact("1-" + tag, "Requires-Dist: other")
                report = compare([left, right])
                self.assertEqual(report.status, "differ")
                self.assertEqual(report.examples, ())

    def test_expensive_sample_search_still_keeps_all_fields(self) -> None:
        fields = [f"Provides-Extra: opt-{i}" for i in range(80)]
        fields.extend(f"Requires-Dist: pkg-{i}" for i in range(220))
        left = artifact("py3-none-any", *fields)
        right = artifact("1-py3-none-any", *fields, "Requires-Dist: absent; python_version < '3'")
        report = compare([left, right])
        self.assertEqual(report.status, "differ")
        self.assertEqual(report.examples, ())
        self.assertEqual(len(report.differences), 1)

    def test_direct_reference_compared_without_including_uri(self) -> None:
        url = "https://alice:very-private@example.org/private/path.whl"
        a = artifact(LINUX, f"Requires-Dist: dep @ {url}")
        b = artifact(WINDOWS, f"Requires-Dist: dep @ {url}?secret=value")
        result = compare([a, b])
        self.assertEqual(result.status, "differ")
        output = json_report(result)
        self.assertIn(hashlib.sha256(url.encode()).hexdigest(), output)
        self.assertNotIn("private", output)
        self.assertNotIn("secret", output)

    def test_file_identity_and_input_cardinality(self) -> None:
        left = artifact(LINUX)
        for inputs in [
            [],
            [left],
            [left, left],
            [left, Artifact("demo_pkg-1.1-py3-none-any.whl", left.metadata)],
            [left, Artifact("wrong-1.0-py3-none-any.whl", left.metadata)],
            [left, Artifact("demo_pkg-1-py3-none-any.whl", left.metadata, "https://example.org")],
        ]:
            with self.subTest(inputs=inputs), self.assertRaises(InputError):
                compare(inputs)
        with patch("wheelaccord.compare.MAX_WHEELS", 1), self.assertRaises(InputError):
            compare([left, artifact(WINDOWS)])

    def test_distinct_build_numbers_and_equivalent_release_spellings(self) -> None:
        original = artifact("py3-none-any")
        rebuilt = Artifact("Demo.Pkg-1.0.0-9-py3-none-any.whl", original.metadata)
        self.assertEqual(compare([original, rebuilt]).status, "agree")

    def test_bad_filename_or_excessive_tag_expansion(self) -> None:
        many = ".".join(f"cp{i}" for i in range(11))
        for name in [
            "pkg-1-py3-.none-any.whl",
            "foo-1-py3-none-a+b.whl",
            "../name.whl",
            "foo-1-py3-none-any.whl\n",
            "broken-1-py3-none-#.whl",
            f"foo-1-{many}-{many}-{many}.whl",
            "foo--py3-none-any.whl",
        ]:
            with self.subTest(name=name), self.assertRaises(InputError):
                parse_filename(name)

    def test_invalid_metadata_fails_closed(self) -> None:
        header = HEADER.encode()
        bad = [
            b"",
            b"\xff",
            b"unknown: value",
            b"x" * 2_097_153,
            b"bad\n" + header,
            header.replace(b"2.4", b"3.0"),
            header.replace(b"Demo.Pkg", b"-name"),
            header.replace(b"Demo.Pkg", b"other"),
            header.replace(b"1.0", b"bad version"),
            header + b"Requires-Python: >=3\nRequires-Python: <4",
            header + b"Version: 1.0",
            header + b"Requires: pkg",
            header + b"Requires-Dist: ",
            header + b"Requires-Python: ,",
            header + b"Requires-Python: 3.10",
            header + b"Provides-Extra: not a name",
            header + b"Requires-Dist: wrong ^4",
            header + b"Requires-Dist: foo; 'a' in extras",
            header + rb"Requires-Dist: foo; os_name == 'x\ny'",
            header + rb"Requires-Dist: foo; sys_platform == '\ud800'",
            header + b"Requires-Dist: abc\x1b[2K",
            header + b"Requires-Dist: " + b"a" * 8193,
            header + b"Requires-Dist: a\n" * 2046,
        ]
        for content in bad:
            with (
                self.subTest(content=content[:90]),
                self.assertRaisesRegex(InputError, "win_amd64"),
            ):
                compare([artifact(LINUX), Artifact(artifact(WINDOWS).filename, content)])
