# Changelog

## 0.2.0

### Check the wheels a lockfile actually lists

* `wheelaccord lock --preview` lists comparable public PyPI releases from
  `uv.lock` offline. Use `--fetch` to compare those wheel sets, or add
  `--only NAME` to limit which projects you send to PyPI. This command
  requires Python 3.11+. The other commands still support Python 3.10.
* A bare project name in `pypi` selects the highest stable version with a
  non-yanked wheel. Use `NAME==VERSION` for a repeatable release selection.
* `check --recursive` and the Action's `recursive` input can collect the
  same release from separate build-job directories.

### Read and share results

* `-o` infers the format from a JSON, Markdown or HTML filename unless
  `--format` is set. Existing files are refused before contacting PyPI.
* Standalone reports include a searchable release browser, a status
  filter, declaration search for longer tables and a dark theme. Saving
  a lock comparison as JSON preserves the full selection and skip counts.
* The Action now exposes `html-report`, `wheel-count` and `group-count`
  alongside `status` and `report`. Failed comparisons still fail the job.
  A completed difference includes both reports.

### Fixes

* Reject ambiguous metadata paths and malformed or empty specifiers.
  Preserve significant marker literals and handle arbitrary equality
  without treating its operand as an ordinary version.
* Reject an empty path argument before it can select the current
  directory. Use `.` to check the working directory explicitly.
* Distinguish insufficient input, a difference without an illustrative
  environment, and a failed output stream from an agreement.
* Validate wheel tags, source distribution contents and standalone
  applications against the checkout during release checks.

## 0.1.0

* Compare `Requires-Dist`, `Provides-Extra` and `Requires-Python` across
  local wheels or an exact PyPI release. Export text, Markdown, JSON
  or offline HTML and run the comparison in GitHub Actions.
* Reproduce a synthetic cross-platform lock discrepancy, inspect six
  published releases and replay a recorded PyPI sample.
