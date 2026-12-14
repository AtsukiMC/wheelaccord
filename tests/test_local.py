"""Wheel discovery, identity and bounded ZIP reads. No network access."""

from __future__ import annotations

import os
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from zipfile import ZIP_BZIP2, ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

from wheelaccord import local
from wheelaccord.local import read_wheels
from wheelaccord.model import Artifact, InputError

FILENAME = "demo_pkg-1.0-py3-none-any.whl"
MEMBER = "demo_pkg-1.0.dist-info/METADATA"
CONTENT = b"Metadata-Version: 2.3\nName: demo-pkg\nVersion: 1.0\n\n"


def wheel(
    path: Path,
    *,
    member: str | ZipInfo = MEMBER,
    data: bytes = CONTENT,
    compression: int = ZIP_DEFLATED,
) -> Path:
    with ZipFile(path, "w", compression) as archive:
        archive.writestr(member, data)
    return path


class LocalTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.path = self.root / FILENAME
        self.other = self.root / "demo_pkg-1.0-cp312-cp312-win_amd64.whl"

    def test_mixed_inputs_are_sorted_by_basename_without_recursion(self) -> None:
        wheel(self.path, compression=ZIP_STORED)
        (self.root / "demo_pkg-1.0.tar.gz").touch()
        nested = self.root / "nested"
        nested.mkdir()
        (nested / "broken.whl").touch()
        other = wheel(nested / self.other.name)
        results = read_wheels(iter([self.root, other]))
        self.assertEqual(results, [Artifact(other.name, CONTENT), Artifact(FILENAME, CONTENT)])

    def test_recursive_scan_merges_nested_jobs_in_filename_order(self) -> None:
        linux = self.root / ".linux" / "dist"
        windows = self.root / "win"
        linux.mkdir(parents=True)
        windows.mkdir()
        (windows / "empty").mkdir()
        (windows / "demo_pkg-1.0.tar.gz").touch()
        first = wheel(linux / FILENAME)
        second = wheel(windows / self.other.name)
        with self.assertRaisesRegex(InputError, "no wheels"):
            read_wheels([self.root])
        expected = [Artifact(second.name, CONTENT), Artifact(first.name, CONTENT)]
        for paths in [[self.root], [linux, windows], [second, linux]]:
            with self.subTest(paths=paths):
                self.assertEqual(read_wheels(iter(paths), recursive=True), expected)
        with self.assertRaisesRegex(InputError, "no wheels"):
            read_wheels([linux, windows / "empty"], recursive=True)

    def test_recursive_scan_does_not_drop_bad_or_duplicate_wheels(self) -> None:
        nested = self.root / "job"
        nested.mkdir()
        wheel(self.path)
        wheel(nested / FILENAME)
        with self.assertRaisesRegex(InputError, "duplicate"):
            read_wheels([self.root], recursive=True)
        (nested / FILENAME).rename(nested / self.other.with_suffix(".WHL").name)
        with self.assertRaisesRegex(InputError, "filename"):
            read_wheels([self.root], recursive=True)

    def test_unreadable_subdirectory_stops_the_whole_check(self) -> None:
        nested = self.root / "job"
        nested.mkdir()
        wheel(self.path)
        self.assertEqual(len(read_wheels([self.root])), 1)
        with (
            os.scandir(self.root) as entries,
            patch.object(
                os, "scandir", side_effect=[entries, PermissionError("unreadable job")]
            ) as scan,
        ):
            with self.assertRaisesRegex(InputError, "unreadable job"):
                read_wheels([self.root], recursive=True)
            scan.assert_called_with(nested)

    def test_recursive_scan_never_follows_links_or_windows_junctions(self) -> None:
        # Simulate Windows reparse points even on POSIX, without symlink privileges.
        link = Mock()
        link.name = "link"
        link.stat.return_value = SimpleNamespace(st_mode=stat.S_IFLNK)
        junction = Mock()
        junction.name = "junction"
        junction.stat.return_value = SimpleNamespace(
            st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT
        )
        with patch.object(os, "scandir") as scan:
            scan.return_value.__enter__.return_value = [link, junction]
            with self.assertRaisesRegex(InputError, "no wheels"):
                read_wheels([self.root], recursive=True)
            scan.assert_called_once_with(self.root)
            for entry in [link, junction]:
                entry.stat.assert_called_once_with(follow_symlinks=False)
        with patch.object(Path, "lstat", return_value=link.stat.return_value):
            with self.assertRaisesRegex(InputError, "no symlinks"):
                read_wheels([self.path], recursive=True)

    @patch.object(local, "_MAX_RECURSIVE_DEPTH", 2)
    def test_recursive_depth_limit_counts_from_each_supplied_root(self) -> None:
        level_two = self.root / "a" / "b"
        level_two.mkdir(parents=True)
        wheel(level_two / FILENAME)
        self.assertEqual(len(read_wheels([self.root], recursive=True)), 1)
        (level_two / "c").mkdir()
        with self.assertRaisesRegex(InputError, "depth 2"):
            read_wheels([self.root], recursive=True)
        self.assertEqual(len(read_wheels([level_two], recursive=True)), 1)

    @patch.object(local, "_MAX_RECURSIVE_ENTRIES", 3)
    def test_recursive_entry_budget_spans_roots_and_counts_unrelated_files(self) -> None:
        a, b = self.root / "a", self.root / "b"
        a.mkdir()
        b.mkdir()
        wheel(a / FILENAME)
        wheel(b / self.other.name)
        (a / "other").touch()
        self.assertEqual(len(read_wheels([a, b], recursive=True)), 2)
        (b / "extra").touch()
        with self.assertRaisesRegex(InputError, "3 entries"):
            read_wheels([a, b], recursive=True)
        self.assertEqual(len(read_wheels([a, b])), 2)

    def test_legacy_names_build_tags_and_normalized_versions(self) -> None:
        path = self.root / "Demo.Pkg-1.0-2-py2.py3-none-any.whl"
        wheel(path, member="demo_pkg-1.0.0.dist-info/METADATA")
        with ZipFile(path, "a") as archive:
            archive.writestr("demo_pkg-1.0.0.dist-info/", b"")
            archive.writestr("demo_pkg-1.0.0.dist-info/licenses/METADATA", b"ignored")
            archive.writestr("vendor/other-1.dist-info/METADATA", b"ignored")
        self.assertEqual(read_wheels([path]), [Artifact(path.name, CONTENT)])

    def test_empty_missing_and_malformed_inputs(self) -> None:
        wrong_type = self.root / "demo_pkg-1.0.tar.gz"
        wrong_type.touch()
        for paths in ([], [self.path], [self.root], [wrong_type]):
            with self.subTest(paths=paths), self.assertRaises(InputError):
                read_wheels(paths)
        wheel(self.path)
        empty = self.root / "empty"
        empty.mkdir()
        with self.assertRaisesRegex(InputError, "no wheels"):
            read_wheels([self.path, empty])
        wheel(self.root / "missing-tags.whl")
        with self.assertRaisesRegex(InputError, "filename"):
            read_wheels([self.root])

    def test_misnamed_wheel_is_not_silently_ignored(self) -> None:
        wheel(self.path)
        wheel(self.other.with_suffix(".WHL"))
        with self.assertRaisesRegex(InputError, "filename"):
            read_wheels([self.root])

    def test_repeated_path_or_basename_is_ambiguous(self) -> None:
        wheel(self.path)
        nested = self.root / "nested"
        nested.mkdir()
        wheel(nested / FILENAME)
        for other in (self.path, nested):
            with self.subTest(other=other), self.assertRaisesRegex(InputError, "duplicate"):
                read_wheels([self.root, other])

    def test_directory_entry_must_be_a_regular_file(self) -> None:
        self.path.mkdir()
        with self.assertRaisesRegex(InputError, "regular wheel"):
            read_wheels([self.root])

    def test_missing_misnamed_or_mismatched_metadata(self) -> None:
        for member in (
            "METADATA",
            "nested/" + MEMBER,
            "demo_pkg-1.0.dist-info/WHEEL",
            "demo_pkg-2.0.dist-info/METADATA",
            "demo_pkg-1.0 .dist-info/METADATA",
            "demo_pkg-1.0-0.dist-info/METADATA",
            "other-1.0.dist-info/METADATA",
            "demo_pkg.dist-info/METADATA",
        ):
            with self.subTest(member=member), self.assertRaises(InputError):
                read_wheels([wheel(self.path, member=member)])

    def test_second_dist_info_even_without_another_metadata(self) -> None:
        with ZipFile(wheel(self.path), "a") as archive:
            archive.writestr("other-1.0.dist-info/WHEEL", b"")
        with self.assertRaisesRegex(InputError, "one top-level"):
            read_wheels([self.path])

    def test_duplicate_metadata_entries(self) -> None:
        with ZipFile(wheel(self.path), "a") as archive, self.assertWarns(UserWarning):
            archive.writestr(MEMBER, b"other")
        with self.assertRaisesRegex(InputError, "duplicate"):
            read_wheels([self.path])

    def test_ambiguous_metadata_aliases_are_not_ignored(self) -> None:
        for alias in (
            "./" + MEMBER,
            MEMBER.replace("/", "//"),
            MEMBER.replace("/", "/./"),
            MEMBER.lower(),
            MEMBER + "/",
            MEMBER + "/child",
        ):
            with self.subTest(alias=alias):
                with ZipFile(wheel(self.path), "a") as archive:
                    archive.writestr(alias, b"")
                with self.assertRaisesRegex(InputError, "ambiguous"):
                    read_wheels([self.path])

        # Keep the literal backslash on disk even when creating this ZIP on Windows.
        alternative = MEMBER.replace("/", "@")
        with ZipFile(wheel(self.path), "a") as archive:
            archive.writestr(alternative, b"")
        self.path.write_bytes(
            self.path.read_bytes().replace(alternative.encode(), MEMBER.replace("/", "\\").encode())
        )
        with self.assertRaisesRegex(InputError, "ambiguous"):
            read_wheels([self.path])

    def test_metadata_marked_as_a_dos_directory(self) -> None:
        directory = ZipInfo(MEMBER)
        directory.create_system = 0
        directory.external_attr = stat.FILE_ATTRIBUTE_DIRECTORY
        with self.assertRaisesRegex(InputError, "regular"):
            read_wheels([wheel(self.path, member=directory)])

    def test_symlink_member(self) -> None:
        link = ZipInfo(MEMBER)
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        with self.assertRaisesRegex(InputError, "regular"):
            read_wheels([wheel(self.path, member=link, data=b"elsewhere")])

    def test_invalid_zip_or_corrupt_metadata(self) -> None:
        self.path.write_bytes(b"not a zip")
        with self.assertRaisesRegex(InputError, FILENAME):
            read_wheels([self.path])
        wheel(self.path, compression=ZIP_STORED)
        self.path.write_bytes(self.path.read_bytes().replace(CONTENT, b"x" * len(CONTENT)))
        with self.assertRaisesRegex(InputError, "CRC"):
            read_wheels([self.path])
        with self.assertRaisesRegex(InputError, "empty"):
            read_wheels([wheel(self.path, data=b"")])
        with self.assertRaisesRegex(InputError, "unsupported METADATA compression"):
            read_wheels([wheel(self.path, compression=ZIP_BZIP2)])

    def test_metadata_size_limits_allow_the_exact_boundary(self) -> None:
        wheel(self.path)
        wheel(self.other)
        with patch.object(local, "MAX_METADATA_BYTES", len(CONTENT)):
            self.assertEqual(len(read_wheels([self.root])), 2)
            wheel(self.path, data=CONTENT + b"\n")
            with self.assertRaisesRegex(InputError, "METADATA exceeds"):
                read_wheels([self.root])
        with patch.object(local, "_MAX_TOTAL_METADATA_BYTES", 2 * len(CONTENT)):
            with self.assertRaisesRegex(InputError, "combined METADATA"):
                read_wheels([self.root])
            wheel(self.path)
            self.assertEqual(len(read_wheels([self.root])), 2)

    @patch.object(local, "MAX_WHEELS", 1)
    def test_wheel_count_limit(self) -> None:
        wheel(self.path)
        self.assertEqual(len(read_wheels([self.root])), 1)
        wheel(self.other)
        with self.assertRaisesRegex(InputError, "at most 1"):
            read_wheels([self.root])

    @patch.object(local, "_MAX_ARCHIVE_READ_BYTES", 1024)
    def test_archive_read_limit_applies_to_directory_not_unrelated_payload(self) -> None:
        with ZipFile(wheel(self.path), "a") as archive:
            archive.writestr("large.so", b"x" * 8192)
        self.assertEqual(read_wheels([self.path]), [Artifact(FILENAME, CONTENT)])
        with ZipFile(self.path, "a") as archive:
            for i in range(30):
                archive.writestr(f"payload/{i}", b"")
        with self.assertRaisesRegex(InputError, "archive read limit"):
            read_wheels([self.path])
