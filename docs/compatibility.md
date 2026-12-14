# Can I get a wheel for this Python and platform?

Use `find` before changing Python versions or when an installer starts
building a package from source. It checks a single project's files on
public PyPI. You can run it on a different machine from the one you plan
to use.

```sh
wheelaccord find numpy
wheelaccord find numpy==1.26.4 --python 3.13 --target windows-x64
wheelaccord find numpy==2.1.0 --python 3.13.2 --target windows-x64 -o review.json
```

For example, the project snapshot used for development lists a Windows x64
wheel for NumPy 1.26.4 on Python 3.12. On 3.13 the same pin returns
`tags`. The first newer match is `numpy==2.1.0`, with
`numpy-2.1.0-cp313-cp313-win_amd64.whl`. This crosses a major version.
Review the project's migration notes and test your dependencies before
you change a pin. PyPI listings can change.

The command sends the normalized project name to PyPI in one
[Simple API](https://packaging.python.org/en/latest/specifications/simple-repository-api/)
request. It reads filenames, withdrawal flags and per-file
`Requires-Python` values. It never requests a file URL, downloads
wheel contents, builds a source archive or installs anything.

## Choose the environment

With no overrides, Wheel Accord uses the running interpreter's
major, minor and patch version and its exact
[`packaging.tags.sys_tags()`](https://packaging.pypa.io/en/stable/tags.html)
sequence. This includes host-specific ABI and platform information.
Run the command with your intended interpreter for the closest local check.

Either override models a standard, GIL-enabled CPython build. Explicit
Python versions range from 3.8 through 3.15. `--python 3.13` means
**3.13.0**. Pass all three numbers for patch-sensitive requirements.
With only `--python`, the platform tags come from the host. With only
`--target`, the version comes from the running interpreter.

| Target | Platform assumptions |
| --- | --- |
| `windows-x64` | 64-bit x86 Windows, `win_amd64` |
| `windows-arm64` | Native ARM64 Windows, `win_arm64` |
| `macos-arm64` | macOS 15 on Apple silicon, including compatible `universal2` tags |
| `macos-x64` | macOS 15 on Intel, including compatible universal binaries |
| `linux-x64` | x86-64, glibc 2.36, `manylinux` back to glibc 2.5 |
| `linux-arm64` | AArch64, glibc 2.36, `manylinux` back to glibc 2.17 |

The Linux profiles include the corresponding native `linux_*` tag and
legacy `manylinux` aliases. They exclude `musllinux`. Explicit profiles
do not simulate emulation, debug builds or free-threaded interpreters.
The [wheel tags](https://packaging.python.org/en/latest/specifications/platform-compatibility-tags/)
include standard CPython, stable ABI (`abi3`) and generic Python tags,
so a wheel tagged for an older interpreter can still match.

## Read a result

A bare project name chooses the highest stable public release, including
a release with only source archives. This differs from the `pypi`
declaration check, which needs a release with wheels. Pin an exact
version to check a prerelease. Version order and equality follow
[PEP 440](https://packaging.python.org/en/latest/specifications/version-specifiers/).
A stable public release can be a post-release. It cannot be a development
release, prerelease or local version. Yanked files never qualify.

| Status | Meaning |
| --- | --- |
| `match` | At least one wheel has an accepted tag and allows this Python version. |
| `missing` | The requested version is absent from this project's index. |
| `no-stable` | The project has no selectable stable release. |
| `yanked` | All listed files for the pinned release were withdrawn. |
| `no-wheel` | The release is known but has no non-yanked wheels. |
| `python` | All wheels reject this Python version, or every wheel with a matching tag rejects it. |
| `tags` | At least one wheel permits this Python version but no wheel has a matching tag. |

The exit code is **0** for `match`, **1** for the other completed results
and **2** for an incomplete search. An unknown project or an invalid
index is an error. A suggested replacement leaves the original status
and exit code unchanged.

If the selected pin has no match, the search tries **the lowest newer
stable release** with a matching wheel. If none qualifies, it tries
the highest older one. The suggestion may require a major upgrade or
a downgrade. No packages change.

Use `--format json` or a new output path ending in `.json` for structured
results. The version 1 object includes `project`, the normalized query
`requested`, the checked `pin`, `python`, `target`, `status` and
`wheel_count` before tag or Python filtering. `matches` lists all matching
filenames in tag preference order, then filename order. Text shows one
example. `replacement` and `replacement_wheel` are both null if no
alternative is suggested.

## Limits and offline use

* A missing or null `Requires-Python` adds no restriction. The search
  cannot confirm the metadata inside the wheel. A match does not prove
  dependency resolution, native library availability or runtime behavior.
* The reader uses the [PyPI network limits](comparison.md#resource-limits)
  and accepts indexes up to 32 MiB. It recognizes wheel filenames and
  standard `.tar.gz` and `.zip` source distributions, plus releases
  listed in the index's optional `versions` array. Unorderable historic
  version strings are ignored.
* A malformed non-yanked wheel tag or `Requires-Python` on the checked
  version stops the search. Such releases are excluded from suggestions
  and the offline catalog. A zero in the catalog means that a valid
  release has no matching wheel for the selected profiles.

With saved Simple JSON you can repeat the search without network access.

```python
from pathlib import Path
from wheelaccord.compat import catalog, find_in_index

index = Path("numpy.json").read_bytes()
result = find_in_index(index, "numpy==1.26.4", python="3.13", target="windows-x64")
print(result.status, result.replacement)

targets = [("3.13", "windows-x64"), ("3.13", "macos-arm64")]
for version, mask in catalog(index, "numpy", targets=targets):
    if mask & 1 and mask & 2:
        print(version)
```

`catalog` returns stable public versions in ascending order. Bit `i` is
set when at least one wheel matches entry `i` in the target list,
starting at zero. A project with no qualifying versions returns an empty list.
