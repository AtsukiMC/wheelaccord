"""Public wheel searches and the offline compatibility matrix use only index bytes."""

from __future__ import annotations

import json
import sys
import unittest
from dataclasses import asdict
from unittest.mock import patch

from packaging.tags import Tag

from wheelaccord import compat, pypi
from wheelaccord.compat import TARGETS, catalog, find, find_in_index
from wheelaccord.model import InputError

PROJECT = "demo-pkg"
WIN = "cp313-cp313-win_amd64"
ARM = "cp313-cp313-win_arm64"
ANY = "py3-none-any"
WINDOWS = {"python": "3.13", "target": "windows-x64"}


def wheel(version="1", tag=ANY, *, requires=None, yanked=False):
    return {
        "filename": f"demo_pkg-{version}-{tag}.whl",
        "requires-python": requires,
        "yanked": yanked,
    }


def index(*files, **options):
    data = {"name": "Demo.Pkg", "meta": {"api-version": "1.4"}, "files": files}
    return json.dumps(dict(data, **options)).encode()


class CompatibilityTests(unittest.TestCase):
    def setUp(self):
        block = patch.object(pypi, "HTTPSConnection", side_effect=AssertionError("live request"))
        self.addCleanup(block.stop)
        self.network = block.start()

    def test_one_public_index_request_and_no_file_urls_used(self):
        data = index(
            {**wheel("1", ARM), "url": "https://invalid.example/forbidden"},
            {"filename": "demo-pkg-0.1.egg"},
            {"filename": "demo_pkg-2-py3-none-any.whl"},
        )
        with patch.object(pypi, "_get", return_value=data) as read:
            result = find("Demo_Pkg==1.0", **WINDOWS)
        read.assert_called_once()
        host, path, limit, _, accept = read.call_args.args
        self.assertEqual((host, path, limit), ("pypi.org", "/simple/demo-pkg/", 32 * 1024**2))
        self.assertEqual(accept, "application/vnd.pypi.simple.v1+json")
        self.assertEqual(result, find_in_index(data, "DEMO.PKG==1.0", **WINDOWS))
        self.assertEqual(result.project, PROJECT)
        self.assertEqual(result.requested, result.pin)
        self.assertEqual(result.pin, "demo-pkg==1.0")
        self.assertEqual(result.status, "tags")
        self.assertEqual(result.wheel_count, 1)
        self.assertEqual(result.matches, ())
        self.assertEqual(result.replacement, "demo-pkg==2")
        self.assertEqual(result.replacement_wheel, "demo_pkg-2-py3-none-any.whl")
        self.assertNotIn("forbidden", json.dumps(asdict(result)))

    def test_invalid_selectors_fail_before_contacting_pypi(self):
        for query in ("", "pkg==", "demo>=1", "foo==1.*", "x[extra]", "https://invalid.example"):
            with self.subTest(query=query), self.assertRaises(InputError):
                find(query)
        for python in ("", "3", "3.7", "3.16", "3.13rc1", "3.13.01", "3.10.1.0", "3.8\n", "４.１"):
            with self.subTest(python=python), self.assertRaisesRegex(InputError, "Python"):
                find(PROJECT, python=python)
        for target in ("", "win32", "linux-i686", "macos"):
            with self.subTest(target=target), self.assertRaisesRegex(InputError, "target"):
                find(PROJECT, target=target)
        self.network.assert_not_called()

    def test_host_default_uses_exact_interpreter_tags_and_patch(self):
        actual = ".".join(map(str, sys.version_info[:3]))
        exact = wheel(tag="cp315-cp315t-linux_x86_64", requires=f"=={actual}")
        with patch.object(
            compat.tags, "sys_tags", return_value=[Tag("cp315", "cp315t", "linux_x86_64")]
        ):
            result = find_in_index(index(exact, wheel()), PROJECT)
        self.assertEqual((result.target, result.python), ("host", actual))
        self.assertEqual(result.matches, (exact["filename"],))
        self.assertEqual(result.status, "match")
        self.assertIsNone(result.replacement)
        self.assertIsNone(result.replacement_wheel)

    def test_one_override_reuses_the_other_host_setting(self):
        with patch.object(compat.tags, "platform_tags", return_value=iter(["win_arm64"])):
            found = find_in_index(index(wheel(tag=ARM)), PROJECT, python="3.13")
        self.assertEqual((found.status, found.target, found.python), ("match", "host", "3.13.0"))
        found = find_in_index(index(wheel()), PROJECT, target="macos-arm64")
        self.assertEqual(found.python, ".".join(map(str, sys.version_info[:3])))

    def test_explicit_cpython_ranks_native_before_stable_abi_and_generic_tags(self):
        files = [
            wheel(tag=tag)
            for tag in (
                "py2.py3-none-any",
                "cp38-abi3-win_amd64",
                WIN,
                ARM,
                "cp314-abi3-win_amd64",
                "cp313-cp313t-win_amd64",
                "cp313-abi3t-win_amd64",
                "cp313-cp313-win32",
            )
        ]
        found = find_in_index(index(*files), PROJECT, **WINDOWS)
        self.assertEqual(found.matches, tuple(files[i]["filename"] for i in [2, 1, 0]))
        arm = find_in_index(index(*files), PROJECT, python="3.13", target="windows-arm64")
        self.assertEqual(arm.matches, tuple(files[i]["filename"] for i in [3, 0]))

    def test_apple_platform_version_cpu_and_universal_binaries(self):
        files = [
            wheel(tag="cp313-cp313-macosx_" + suffix)
            for suffix in (
                "11_0_arm64",
                "10_9_x86_64",
                "10_9_universal2",
                "15_0_universal2",
                "26_0_universal2",
            )
        ]
        for target, specific in (("macos-arm64", 0), ("macos-x64", 1)):
            found = find_in_index(index(*files), PROJECT, python="3.13", target=target)
            self.assertEqual(set(found.matches), {files[i]["filename"] for i in (specific, 2, 3)})

    def test_linux_glibc_floors_architectures_and_legacy_aliases(self):
        files = [
            wheel(tag="cp313-cp313-" + platform)
            for platform in (
                "linux_x86_64",
                "manylinux_2_36_x86_64",
                "manylinux_2_37_x86_64",
                "manylinux1_x86_64",
                "manylinux2010_x86_64",
                "manylinux2014_x86_64.manylinux_2_17_x86_64",
                "manylinux_2_16_aarch64",
                "manylinux2014_aarch64",
                "manylinux2010_aarch64",
                "musllinux_1_2_x86_64",
                "manylinux_2_36_aarch64",
                "linux_aarch64",
            )
        ]
        for target, allowed in (("linux-x64", (0, 1, 3, 4, 5)), ("linux-arm64", (7, 10, 11))):
            found = find_in_index(index(*files), PROJECT, python="3.13", target=target)
            self.assertEqual(set(found.matches), {files[i]["filename"] for i in allowed})

    def test_requires_python_is_per_file_and_observes_patch_boundaries(self):
        data = index(wheel(tag=WIN, requires=">=3.13.1,<3.14, "), wheel(tag=ARM))
        found = find_in_index(data, PROJECT, **WINDOWS)
        self.assertEqual((found.python, found.status), ("3.13.0", "python"))
        found = find_in_index(data, PROJECT, target="windows-x64", python="3.13.1")
        self.assertEqual(found.status, "match")
        data = index(wheel(tag=ARM, requires="!=3.13.*"))
        self.assertEqual(find_in_index(data, PROJECT, **WINDOWS).status, "python")
        data = index(wheel(tag=WIN, requires="===3.13"))
        self.assertEqual(find_in_index(data, PROJECT, **WINDOWS).status, "python")

    def test_prefer_lowest_newer_stable_even_when_older_matches(self):
        files = (
            wheel("1.12"),
            wheel("1.2", ARM),
            wheel("1.3+local"),
            wheel("1.4", yanked=""),
            wheel("1.1"),
            wheel("1.5.dev0"),
            wheel("1.7rc1"),
            wheel("1.8", requires=">=3.14"),
            wheel("1.10.post2"),
            wheel("1.11"),
            wheel("1.10.post1", WIN),
            wheel("1.6", ARM),
        )
        result = find_in_index(index(*files), PROJECT + "==1.2", **WINDOWS)
        self.assertEqual(result.replacement, "demo-pkg==1.10.post1")
        self.assertEqual(result.replacement_wheel, files[-2]["filename"])
        self.assertEqual(
            result, find_in_index(index(*reversed(files)), PROJECT + "==1.2", **WINDOWS)
        )
        latest = find_in_index(index(*files), PROJECT, **WINDOWS)
        self.assertEqual((latest.requested, latest.pin), (PROJECT, "demo-pkg==1.12"))

    def test_source_only_latest_is_not_silently_replaced(self):
        data = index(
            wheel("1.1"),
            wheel("1.9"),
            wheel("1.10"),
            {"filename": "demo-pkg-2.tar.gz"},
            {"filename": "demo_pkg-2.zip"},
            wheel("3", yanked=True),
            wheel("4rc1"),
        )
        latest = find_in_index(data, PROJECT, **WINDOWS)
        self.assertEqual(
            (latest.pin, latest.status, latest.wheel_count), ("demo-pkg==2", "no-wheel", 0)
        )
        self.assertEqual(latest.replacement, "demo-pkg==1.10")
        missing = find_in_index(data, PROJECT + "==1.8", **WINDOWS)
        self.assertEqual((missing.status, missing.replacement), ("missing", "demo-pkg==1.9"))
        yanked = find_in_index(data, PROJECT + "==3", **WINDOWS)
        self.assertEqual((yanked.status, yanked.replacement), ("yanked", "demo-pkg==1.10"))

    def test_no_stable_and_explicit_prerelease(self):
        data = index(wheel("1", yanked="reason"), wheel("2rc1"), versions=["1", "2rc1", "legacy"])
        bare = find_in_index(data, PROJECT, **WINDOWS)
        self.assertEqual((bare.status, bare.pin, bare.replacement), ("no-stable", None, None))
        self.assertEqual(find_in_index(data, PROJECT + "==2rc1", **WINDOWS).status, "match")
        self.assertEqual(find_in_index(data, PROJECT + "==1", **WINDOWS).status, "yanked")
        self.assertEqual(
            find_in_index(index(versions=["2"]), PROJECT, **WINDOWS).status, "no-wheel"
        )

    def test_malformed_release_fails_direct_check_and_cannot_be_recommended(self):
        for invalid in (
            wheel("2", tag="bad"),
            {"filename": "another-2-py3-none-any.whl"},
            *(
                wheel("2", tag=WIN, requires=bad)
                for bad in (
                    ">=3,,<4",
                    "=== ",
                    ">3.10.*",
                    ">=3.12\n",
                    0,
                    [],
                    "x" * 8193,
                )
            ),
        ):
            data = index(wheel("1", ARM), wheel("2"), invalid, wheel("3"))
            with self.subTest(invalid=str(invalid)[:100]), self.assertRaises(InputError):
                find_in_index(data, PROJECT + "==2", **WINDOWS)
            self.assertEqual(
                find_in_index(data, PROJECT + "==1", **WINDOWS).replacement, "demo-pkg==3"
            )
            self.assertEqual(
                catalog(data, PROJECT, targets=[("3.13", "windows-x64")]), [("1", 0), ("3", 1)]
            )

    def test_invalid_index_and_duplicate_or_ambiguous_entries_fail_closed(self):
        for data in (
            index(wheel(), name="wrong"),
            index(wheel(), wheel(yanked=True)),
            index(wheel(yanked=1)),
            index(versions=False),
            index(versions=[1]),
            index({"filename": "x" * 513}),
            index({}),
            b"invalid",
        ):
            with self.subTest(data=data[:100]), self.assertRaises(InputError):
                find_in_index(data, PROJECT, **WINDOWS)
        with patch.object(pypi, "_MAX_INDEX_BYTES", 5), self.assertRaisesRegex(InputError, "index"):
            find_in_index(index(), PROJECT, **WINDOWS)

    def test_legacy_files_do_not_block_known_versions(self):
        files = (
            {"filename": "other-0.tar.gz"},
            {"filename": "broken.zip"},
            wheel("legacy"),
            wheel("1.0", tag=WIN),
            wheel("1", tag=ARM),
        )
        found = find_in_index(index(*files), PROJECT, **WINDOWS)
        self.assertEqual((found.status, found.wheel_count), ("match", 2))
        self.assertEqual(found, find_in_index(index(*reversed(files)), PROJECT, **WINDOWS))

    def test_catalog_matches_individual_searches_and_bit_order_beyond_32_targets(self):
        targets = [(f"3.{minor}", target) for minor in range(8, 16) for target in TARGETS]
        data = index(
            wheel("2", WIN, requires=">=3.8"),
            wheel("2", ARM, requires=">=3.8"),
            wheel("1.2", requires=">=3.13"),
            wheel("1.1", yanked=""),
            wheel("2.1.dev0"),
            wheel("2.1+local"),
            wheel("3", "cp38-abi3-manylinux_2_28_x86_64", requires="<3.13"),
            {"filename": "demo_pkg-1.10.tar.gz"},
        )
        rows = catalog(data, "Demo.Pkg", targets=targets)
        self.assertEqual([version for version, _ in rows], ["1.2", "1.10", "2", "3"])
        self.assertEqual(rows[0][1], ((1 << 18) - 1) << 30)
        self.assertEqual(rows[1][1], 0)
        self.assertEqual(rows[2][1], 3 << 30)
        for version, bits in rows:
            for i, (python, target) in enumerate(targets):
                found = find_in_index(data, f"{PROJECT}=={version}", python=python, target=target)
                self.assertEqual(
                    bool(1 << i & bits), bool(found.matches), (version, python, target)
                )
