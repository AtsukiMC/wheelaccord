# Review changes to requirements.txt

`wheelaccord pins` checks whether a wheel exists for each selected
version. It can write a **separate copy** with changes you explicitly
approve. It never calls pip, downloads packages or resolves transitive
dependencies. For a single package or an unpinned name, try
[`wheelaccord find`](compatibility.md).

## Walk through a failure

Create a file called `requirements.txt` with these three lines.

```text
numpy==1.26.4
pandas==2.2.3
requests==2.34.2
```

First, inspect the selection offline. The preview displays the normalized
names and versions. With `--fetch`, only the project names are sent to
public PyPI. Choose public names you intend to disclose. Narrow the
selection with `--only numpy` or several `--only` flags.

```sh
wheelaccord pins requirements.txt --preview
wheelaccord pins requirements.txt --fetch --target windows-x64 --python 3.13
```

For this example PyPI listed wheels for pandas and requests. NumPy
1.26.4 had no matching Windows x64 tag for CPython 3.13, so the check
returned **1**. Choose which constraint you can change.

* **Keep all pins.** Change the check to `--python 3.12`. All three
  versions had matching wheels. Check whether the rest of your project
  supports Python 3.12.
* **Keep Python 3.13.** The first newer matching NumPy version was
  `2.1.0`. This is a major upgrade. Read the
  [NumPy 2 migration guide](https://numpy.org/doc/2.0/numpy_2_0_migration_guide.html)
  and check your other dependencies before deciding to proceed.

To try the second option, approve the exact proposed version. Use fresh
paths for all outputs.

```sh
wheelaccord pins requirements.txt --fetch --target windows-x64 --python 3.13 --accept numpy==2.1.0 -o requirements.review.txt
```

The new file changes just the first line to `numpy==2.1.0`. The approval
command repeats the lookup. It refuses stale, missing or extra approvals.
If multiple selected projects need changes, repeat `--accept NAME==VERSION`
for every proposal. A selected pin without an alternative blocks the
copy. If you limit the selection, the other lines stay in the file
**unchecked**.

## Check with your installer

Review the diff and test in a disposable environment. For example,
these commands ask pip to resolve wheels for Windows x64. They contact
your configured index and can download files. Cross-target resolution
may still evaluate markers on the host.

```sh
python -m pip install --dry-run --ignore-installed --only-binary=:all: --platform win_amd64 --implementation cp --abi cp312 --python-version 3.12 -r requirements.txt
python -m pip install --dry-run --ignore-installed --only-binary=:all: --platform win_amd64 --implementation cp --abi cp313 --python-version 3.13 -r requirements.review.txt
```

Both dry runs resolved on 14 December 2026. Using the original file in
the second command failed with `No matching distribution found for numpy==1.26.4`.
PyPI and resolver behavior can change. Test the resulting installation
and your application on each target. A different release can change
APIs, dependencies, extras, security fixes or binary compatibility.

## Input and output

* The default path is `requirements.txt`. Use a regular UTF-8 file of
  at most 1 MiB. Stable public `NAME==VERSION` pins, extras, blank lines,
  comments and whitespace are supported. For example,
  `Some_Pkg[a,b] == 1.2  # keep this note` checks `some-pkg==1.2`.
  Extras and comments survive the edit. The check only looks for a wheel
  for the base package.
* This is a deliberate subset of
  [pip's requirements format](https://pip.pypa.io/en/stable/reference/requirements-file-format/).
  Duplicate projects, ranges, markers, local or prerelease versions,
  hashes, continuations, options, URLs, encoding directives and nested
  files require manual review. An invalid line anywhere stops the
  operation before network access. Keep hash-pinned inputs intact and
  regenerate them with their original tooling.
* A fetch checks up to 25 selected names, sequentially, using the
  [same target profiles and search order as `find`](compatibility.md).
  The default is your running interpreter. `--python 3.13` models 3.13.0.
* A review copy keeps the input's UTF-8 BOM, line endings, capitalization,
  spacing and final newline if present. Both `pins` and `fix` publish
  complete copies in the destination directory without replacing an
  existing file. On POSIX the destination filesystem must support hard links.
* Exit **0** means all selected pins match, a preview completed, or
  a requested copy was written. Exit **1** means a completed check
  found at least one unmatched pin. Exit **2** means an input, lookup,
  approval or output error. Existing output paths are refused before
  any requests.
* `-f json` writes a version 1 summary to stdout. `selected` is the
  ordered pin list. `skipped` counts unselected projects. `checks` is
  null for a preview or contains one `find` result per selected input.
  `copy_written` distinguishes approval from a clean check.
  `-o` always names the requirements copy, never the summary.
