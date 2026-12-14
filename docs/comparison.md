# Comparison rules and limits

Wheel Accord asks whether a tool that reads one wheel's dependency
declarations can see different declarations depending on its choice.
This is a check for a [resolver assumption](https://docs.astral.sh/uv/reference/internals/resolver/#metadata-consistency).
A difference alone is insufficient to call a release invalid.

## Inputs

* Local mode accepts ordinary files ending in `.whl` and immediate
  directory entries with that extension. It reads a single, top-level
  `.dist-info/METADATA` member. The directory, filename, and metadata must
  agree on project and version. Stored and deflated metadata are supported.
  Nothing is extracted. Symbolic links to wheels are rejected. Pass
  `check -r` to walk nested directories, including hidden directories.
  Directory links and junctions are skipped during discovery. An explicit
  input cannot itself be a link. Every supplied directory must yield a
  wheel. Use a dedicated artifact directory to avoid unrelated builds.
* PyPI mode uses the JSON [Simple Repository API](https://packaging.python.org/en/latest/specifications/simple-repository-api/)
  and [PEP 658](https://peps.python.org/pep-0658/) metadata, including
  [PEP 714](https://peps.python.org/pep-0714/) key handling.
  `NAME==VERSION` is an exact release selector, compared as
  `packaging.version.Version`. For example `1` and `1.0` compare equal,
  while `1.0+local` is distinct. A bare project name selects the maximum
  non-prerelease version that has a non-yanked wheel, including post
  releases. There is no fallback to an older version for a singleton or
  unverifiable release. Pre-releases require an explicit pin.
* The [uv.lock reader](lockfile.md) previews public multi-wheel entries
  offline. Only `--fetch` contacts PyPI, limiting the comparison to the
  files in the lock, with wheel hashes checked against the index.
* Only non-yanked wheels count, including when the requested release is
  pinned. A hash repeated across several files is verified by downloading
  one representative sidecar and assigning those bytes to every file
  advertising that hash. A per-file URL in a report is an evidence link.
  Some of those URLs may never have been requested by the tool.
* Within one comparison, multiple projects, mixed versions, duplicate
  basenames and fewer than two files stop the check. The lock reader
  separates selected releases before comparing them. There is no fallback
  to an sdist or to a project-wide dependency list. A wheel with malformed
  identity or unreadable declarations stops the entire comparison.

## Fields

The parser reads UTF-8 [Core Metadata](https://packaging.python.org/en/latest/specifications/core-metadata/)
versions 1.2 and 2.1 through 2.5. It validates the relevant headers. Other
fields, such as descriptions, authors, build provenance, import names
and license text, are outside the comparison. The old `Requires` field
is unsupported.

| Field | Comparison |
| --- | --- |
| `Requires-Python` | A normalized specifier set, or absence. An explicit `>=3` differs from an omitted header even on a `py3` wheel. |
| `Provides-Extra` | A set of normalized extra names, including extras with no dependencies. |
| `Requires-Dist` | A set of parsed project names, extras, version specifiers or direct references, and marker expressions. |

Names follow [PyPA normalization](https://packaging.python.org/en/latest/specifications/name-normalization/).
Requirement and extra order, duplicate declarations, folded headers,
marker quote style and ordinary formatting differences disappear.
For example, `Demo_Pkg[FAST]>=1.0,<2` and `demo-pkg[fast]<2.0,>=1`
compare equal. Compatible-release precision (`~=1.2` vs `~=1.2.0`),
prefix precision (`==1.*` vs `==1.0.*`) and the text of arbitrary equality
operands (`===1` vs `===1.0`) are preserved. Arbitrary equality ignores
case. A direct URL is represented by a SHA-256 of its UTF-8 text. It
is never fetched.

Each [marker comparison](https://packaging.python.org/en/latest/specifications/dependency-specifiers/#environment-markers)
must have one environment variable and one quoted value. Wheel Accord
rejects comparisons between two variables or two literals because tools
can interpret them inconsistently. Lock-only variables `extras` and
`dependency_groups` cannot be used in wheel metadata. The singular
`extra` is supported.

This is structural normalization. Separate requirement lines are not
merged into a constraint solver. Reordering equivalent Boolean expressions
can produce a difference. The output is unsuitable as a replacement
requirements file.

## Groups and examples

Wheels in a group share all three fields. Group IDs start at `G1` with
the largest group. Ties are broken by first filename in lexical order.
The numbers are local to a report. A majority does not establish the
correct answer.

Each difference lists the groups **where the value is present**.
For a marker example the tool chooses a target wheel and applies the
same environment to both the target group's declarations and another
group's declarations. This simulates reusing metadata while keeping the
installation target fixed. The other wheel need not install on that target.

The first eight groups can each supply one example. G1 is compared to G2
and the others to G1. The search tries the base environment and one
declared target extra at a time, adding each extra's requirements to the
base set. A 25,000-unit budget per target group charges one plus the
combined number of requirements per comparison. This limits the example
search only.

* Samples cover common CPython and generic Python tags on Linux,
  Windows and macOS. Examples use explicit machine and OS values,
  Python patch zero, and a fixed platform release. Generic `py3` starts
  at 3.12 and tries 3.8 through 3.15. `abi3` and `abi3t` can also sample
  later minors. Unknown platforms or interpreters can yield no example.
* Tags suggest candidate examples. They do not specify a full environment.
  The tool does not establish ABI, libc, deployment target or accelerator
  compatibility. An empty example list cannot turn a difference into agreement.
* `target_only` and `other_only` are active direct requirement strings
  under the stated marker values. Two strings can constrain the same
  dependency differently. `other_accepts_python` and `other_declares_extra`
  report the other group's headers separately.

## Python and JSON interfaces

```python
from pathlib import Path

from wheelaccord.compare import compare
from wheelaccord.local import read_wheels
from wheelaccord.model import InputError

try:
    report = compare(read_wheels([Path("dist")]))
except InputError as error:
    raise SystemExit(str(error)) from error

for change in report.differences:
    print(change.field, change.value, change.groups)
```

For a nested build, use `read_wheels([Path("builds")], recursive=True)`.
For remote input use `wheelaccord.pypi.fetch_release("openmm==8.5.0")` or
`wheelaccord.pypi.fetch_latest("openmm")`.
Pass a completed report to `wheelaccord.render.json_report`. Consumers
should read [schema version 1](report.schema.json) and check `status`.
Lock comparisons use a separate [enclosing object](lock.schema.json).
The command returns exit 2 without a completed report for an input error.
An output error can leave a partial file; check the exit code before use.

## Resource limits

| Resource | Limit |
| --- | ---: |
| Files in one check | 512 |
| Filename length / expanded tags per file | 512 characters / 1,024 tags |
| Metadata per wheel | 2 MiB |
| Relevant header count / length | 2,048 headers / 8,192 characters per unfolded value |
| Local metadata total / bytes read from any one ZIP | 64 MiB / 16 MiB |
| Recursive directory depth / entries across all roots | 32 / 10,000 |
| uv.lock size / selected releases per fetch | 8 MiB / 25 |
| PyPI project index / unique metadata per release | 32 MiB / 32 MiB |
| Concurrent sidecar requests | 4 |

The ZIP limit applies to bytes read, including the central directory.
Large native payloads can remain unread. PyPI lookups use a 120-second
budget checked between requests and reads, with a socket timeout of up to
15 seconds. This is not a hard wall-clock limit on DNS or a blocked call.
No redirects, arbitrary index URLs, wheel downloads or automatic retries
are used by the reader.

The resource limits are safeguards for ordinary packaging workflows.
See [security notes](../SECURITY.md) before checking unfamiliar artifacts.
