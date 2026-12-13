"""Wheel discovery, identity and bounded ZIP reads. No network access."""

from __future__ import annotations

import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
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

    def test_legacy_names_build_tags_and_normalized_versions(self) -> None:
        path = self.root / "Demo.Pkg-1.0-2-py2.py3-none-any.whl"
        wheel(path, member="demo_pkg-1.0.0.dist-info/METADATA")
        with ZipFile(path, "a") as archive:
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
