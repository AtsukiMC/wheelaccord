# Changelog

## 0.3.1

* Check mixed requirements files in the offline finder. See the newest
  matching wheel within a stable version range for the selected profile.
* Keep usable rows visible when a file contains unsupported entries.
  Identify skipped lines in the table view and summary without exposing
  URLs or paths. Partial checks cannot produce edited files.
* Expand the downloadable finder to 988 projects and 83,711 releases.

## 0.3.0

* Open a [standalone wheel finder](docs/finder.md) in English or Japanese.
  Check a name, a pip error or exact requirements against the offline
  snapshot. Compare eight Python versions across six platform profiles,
  review proposed changes and save a separate requirements file.
* Use [`find`](docs/compatibility.md) for a live PyPI lookup, including a
  nearby stable alternative if there is no match. [`pins`](docs/pins.md)
  previews project names offline and writes a copy only after explicit
  per-project approvals. Both commands can print JSON.
* Build a custom offline page with `bundle --fetch` and public project
  names, or use cached Simple API JSON with `bundle --index`.
* [`fix`](docs/repair.md) proposes OS markers for local builds. Python
  3.11+ can also write a matching project copy. A new
  [offline experiment](examples/lock-replay/) rebuilds the wheels from
  that copy and checks the resulting lock for Linux and Windows targets.
* Existing comparison schemas and exit codes are unchanged.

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
