# Which wheels did uv put in my lockfile?

`wheelaccord lock` reads an existing `uv.lock` with Python 3.11 or newer.
It compares dependency declarations **only among the wheels in that file**.
A Python version constraint can exclude wheels that a full PyPI check
would include.

## Start offline

```sh
wheelaccord lock --preview
wheelaccord lock path/to/uv.lock --preview --only numpy -o selection.json
```

The default path is `uv.lock`. Preview lists each qualifying public project,
its exact release and wheel count. It makes no network requests. Exit 0
means the selection was read successfully, even when it is empty. Preview
can emit text, JSON or Markdown.

For a comparison, specify `--fetch` explicitly. Repeat `--only NAME`
to request multiple projects. It selects all eligible versions of each
name. If a requested name has no eligible entry, the command exits 2
before making requests.

```sh
wheelaccord lock --fetch --only numpy --only openmm -o review.html
```

With no filter, every eligible release is selected. A comparison requires
between 1 and 25 selected releases. Use smaller batches if needed. The
reader waits one second between releases. One incomplete comparison fails
the entire request with exit 2. A completed run returns 1 if any selected
release differs, otherwise 0. Output filenames must be new.

## Reproduce the example

[Download the result](https://github.com/AtsukiMC/wheelaccord/releases/download/v0.3.0/wheelaccord-lock.html)
or put this `pyproject.toml` in an empty directory.

```toml
[project]
name = "wa-locked-example"
version = "0.1.0"
requires-python = ">=3.11, <3.14"
dependencies = ["openmm==8.3.1", "packaging==26.4", "numpy==2.3.2"]
```

We used uv 0.13.15 and CPython 3.12 on Linux. The first command creates
a lockfile and contacts PyPI. Wheel Accord itself does not invoke uv.

```sh
uv lock --no-config --no-build --no-python-downloads --python 3.12 --default-index https://pypi.org/simple
wheelaccord lock --preview
wheelaccord lock --fetch -o review.html
```

| Release | Non-yanked wheels on PyPI | Wheels in this lock | Locked result |
| --- | ---: | ---: | --- |
| `numpy==2.3.2` | 73 | 51 | All 51 agree |
| `openmm==8.3.1` | 16 | 12 | Six macOS wheels omit `cuda12` and `hip6`. Six Linux and Windows wheels declare both. |

The preview also counts the local project under `other_sources` and the
single wheel for `packaging` under `too_few_wheels`. The last command
returns **1**. Open the report locally. It starts on OpenMM, lists the
aggregate verdict above the project, and can switch to NumPy. **Save JSON**
keeps both releases and the skip counts. Index entries and uv selection
rules can change. Compare the [full releases](../examples/pypi/) separately.

## Scope and privacy

* The lockfile must be a regular UTF-8 TOML file of at most 8 MiB,
  `version = 1`. If present, `revision` must be a non-negative integer.
  Only the fields needed to select wheels are read. This is not a general
  lockfile validator.
* The only qualifying source is a registry at `https://pypi.org/simple`,
  with or without a trailing slash. Other sources, including mirrors,
  editable projects, local paths and Git repositories, are counted and
  skipped. For public PyPI packages, entries with fewer than two wheels
  are skipped before applying `--only`. A selected entry needs a usable
  public file URL and a SHA-256 for every listed wheel.
* Treat the lockfile as input from its author. Preview the public project
  names before allowing requests, especially in a pull request. `--fetch`
  reveals those project names to PyPI and requests selected metadata from
  `files.pythonhosted.org`. The reader never requests a URL supplied by
  the lockfile. It matches each basename and wheel archive digest against
  the PyPI index, then verifies one metadata sidecar per distinct advertised
  metadata digest. Missing, yanked or changed wheels stop the check.
* The tool does not download the wheel archives, recompute archive hashes,
  update the lock, verify which dependencies uv selected or simulate a full
  installation. A match with the index cannot prove that packages are safe.

## JSON contract

[Lock report v1](lock.schema.json) wraps the existing [release report
v1](report.schema.json). Resolve this relative schema reference locally.
The preview has `status: "preview"` and an empty `reports` array.
Completed results have one `reports[i]` for each `releases[i]` in selection
order. The wheel count must match. The pin and wheel version can have
different but equivalent PEP 440 spellings, such as `1.0` and `1.0.0`.
Use the array position when joining them. The viewer may open a later
entry first to show a difference. The exported order is unchanged.
