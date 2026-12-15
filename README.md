# Wheel Accord

[**Try the browser demo (no install required)**](https://atsukimc.github.io/wheelaccord/)

[![CI](https://github.com/AtsukiMC/wheelaccord/actions/workflows/ci.yml/badge.svg)](https://github.com/AtsukiMC/wheelaccord/actions/workflows/ci.yml)
[Download 0.3.1](https://github.com/AtsukiMC/wheelaccord/releases/tag/v0.3.1) ·
[GitHub Action](#github-actions) · [uv.lock](docs/lockfile.md) · [Examples](examples/pypi/) · [日本語](README.ja.md)

**When pip can’t find a matching distribution, see which Python or package version has a wheel.** If you publish wheels, check their dependency declarations across operating systems and prepare a repair before release.

[**Download the offline wheel finder**](https://github.com/AtsukiMC/wheelaccord/releases/download/v0.3.1/wheelaccord-finder.html)
and open the HTML in a browser. No Python installation, sign-in or upload.
Paste a package name, a pip error or drop a requirements file with pins and ranges
such as `numpy>=1.26,<2`. Skipped lines are flagged. External files referenced
by `-c` or `-r` are never loaded. Switch between English and Japanese at the top.

[![Windows x64 example. NumPy 1.26.4 has no wheel for Python 3.13. All three pins have wheels on 3.12. A separate option proposes NumPy 2.1.0 for review.](docs/finder.png)](https://github.com/AtsukiMC/wheelaccord/releases/download/v0.3.1/wheelaccord-finder.html)

In the example, select **3.12** to keep all three package versions.
To keep Python 3.13, review the NumPy 2.1.0 proposal and save a
**separate copy** of the requirements. A major upgrade can break your
application. [Check both options with pip](docs/pins.md#check-with-your-installer).

The [offline snapshot](docs/finder.md) covers 988 projects and 83,711
stable releases on 13–14 December 2026. It compares wheel tags and
`Requires-Python` on 48 CPython profiles. **?** means no data.
A missing wheel may still allow a source build. A matching wheel cannot
guarantee that all dependencies resolve or that the package will run.

| What you need | Start here |
| --- | --- |
| Check current PyPI files for your machine or another platform | [`find`](docs/compatibility.md) |
| Review exact pins without overwriting requirements | [`pins`](docs/pins.md) |
| Make an offline HTML finder for a class or team | [`bundle`](docs/finder.md#make-a-finder-for-a-class-or-a-team) |
| Check wheel dependency declarations before shipping | [`check` and `pypi`](#check-your-release) · [Action](docs/actions.md) |
| Propose OS conditions in a new project file | [`fix`](docs/repair.md) · [Rebuild example](examples/lock-replay/) |
| Compare just the wheels selected by uv | [`lock`](docs/lockfile.md) |

## Run the CLI

With [uv](https://docs.astral.sh/uv/), run a check in an isolated environment.

```sh
uvx --from https://github.com/AtsukiMC/wheelaccord/releases/download/v0.3.1/wheelaccord-0.3.1-py3-none-any.whl wheelaccord pypi openmm==8.5.0
```

With just Python 3.10+, download [wheelaccord.pyz](https://github.com/AtsukiMC/wheelaccord/releases/download/v0.3.1/wheelaccord.pyz)
and verify its [SHA-256](https://github.com/AtsukiMC/wheelaccord/releases/download/v0.3.1/SHA256SUMS).
The file includes the only runtime dependency, [packaging](https://packaging.pypa.io/).

```sh
python wheelaccord.pyz pypi openmm==8.5.0
python wheelaccord.pyz pypi openmm==8.3.1 -o openmm.html
```

The first command returns **0**. The second writes an offline report and
returns **1** for the known difference. Use a new output filename each time.

Use pip in a virtual environment to install the `wheelaccord` command.

```sh
python -m pip install https://github.com/AtsukiMC/wheelaccord/releases/download/v0.3.1/wheelaccord-0.3.1-py3-none-any.whl
```

## Find wheels and review pin changes

For these commands, start with the [three example pins](docs/pins.md#walk-through-a-failure)
in a disposable requirements file. The first and third checks return 1.
Review the change before running the fourth command.

```sh
wheelaccord find numpy==1.26.4 --target windows-x64 --python 3.13
wheelaccord pins requirements.txt --preview
wheelaccord pins requirements.txt --fetch --target windows-x64 --python 3.13
wheelaccord pins requirements.txt --fetch --target windows-x64 --python 3.13 --accept numpy==2.1.0 -o requirements.review.txt
wheelaccord bundle --fetch numpy pandas requests -o workshop.html
```

`find` uses the current interpreter unless you select a target.
`--python 3.13` models standard CPython 3.13.0. Choose x64 or ARM64 for
Windows, macOS 15 or Linux with glibc 2.36.

Preview `pins` offline before `--fetch` sends selected project names to
public PyPI. Repeat `--only NAME` to limit a fetch to at most 25 projects.
Use exact stable pins. Ranges, URLs, hashes and markers require manual
review. A copy requires explicit approval of every proposed change.

For `find` and `pins` a check returns **0** for a match, **1** if a
wheel is missing and **2** for an incomplete check. A successful preview
or copy also returns **0**. `bundle` embeds the specified names and
versions as examples. Review them before sharing the HTML.

## Check your release

A [universal resolver may read one wheel's metadata](https://docs.astral.sh/uv/reference/internals/resolver/#metadata-consistency)
for several platforms. A lockfile can list the right Windows wheel and
still miss a dependency it needs. [Reproduce that failure and its fix](examples/lock-replay/)
offline with three tiny packages.

Wheel Accord shows which files disagree, what each declares, and an example
environment where that could matter. Run it on your builds before publishing,
on a PyPI release, or on the public wheels listed in your `uv.lock`.

```sh
wheelaccord check dist/
wheelaccord check --recursive collected-builds/ -o review.html
wheelaccord check linux/dist/ windows/dist/ macos/dist/ -o audit.json
wheelaccord pypi numpy
wheelaccord pypi numpy==2.3.2 -o summary.md
```

* `check` reads local wheels offline. Supply files or directories containing
  **one project, one version and at least two distinct wheel filenames**.
  Directories are shallow unless you pass `-r`. Source archives are ignored.
* `pypi` checks all non-yanked wheels for an exact release. A bare name
  selects the highest stable version with a non-yanked wheel. Even if it
  has only one wheel, the check stops there. Pin a version for CI.
* Reports go to stdout by default. `-o` infers JSON, Markdown or HTML from
  the extension. `--format text|json|markdown|html` overrides it. Existing
  paths are never overwritten. Errors go to stderr.

| Exit | Result | Meaning |
| ---: | --- | --- |
| 0 | `agree` | All compared wheels agree on the three normalized fields. |
| 0 | `preview` | A lockfile selection was listed offline. No verdict. |
| 1 | `differ` | At least one declaration differs. The report is complete. |
| 2 | Incomplete | Check the input, wheel count, network, metadata or output path. |

## Inspect a uv.lock

This command requires **Python 3.11+**. Preview before sending any project
names to PyPI. Use `--only` repeatedly to narrow the selection.

```sh
wheelaccord lock --preview
wheelaccord lock --fetch --only numpy -o locked.html
```

Only multi-wheel entries from the public PyPI registry qualify. `--fetch`
checks the exact locked filenames and archive hashes against the index,
then verifies metadata sidecars. It leaves the lockfile alone. It does
not run uv, install the inspected projects or download their wheel archives.
[Try a two-project example](docs/lockfile.md) or
[download its report](https://github.com/AtsukiMC/wheelaccord/releases/download/v0.3.1/wheelaccord-lock.html).

## Explore a real release

[![Wheel Accord report for OpenMM 8.3.1. Eight macOS wheels omit two extras that the eight Linux and Windows wheels declare.](docs/openmm.png)](https://github.com/AtsukiMC/wheelaccord/releases/download/v0.3.1/wheelaccord-cases.html)

[Download the interactive report](https://github.com/AtsukiMC/wheelaccord/releases/download/v0.3.1/wheelaccord-cases.html)
and open it locally in a browser. Choose **Browse 6 releases** and switch
from OpenMM 8.3.1 to 8.5.0. All 25 wheels agree after
[OpenMM's upstream fix](https://github.com/openmm/openmm/pull/5207), which
predates this tool.

## GitHub Actions

After collecting the wheel builds, run this step before publication.
Set `recursive` to `"true"` for separate artifact directories.

```yaml
- name: Compare wheel dependencies
  id: accord
  uses: AtsukiMC/wheelaccord@v0.3.1
  with:
    path: collected-builds
    recursive: "true"
```

The runner needs Python 3.10+, pip and Bash. The Action downloads a
[hash-pinned packaging wheel](tools/packaging.txt) into temporary storage.
It writes a job summary and exposes `status` (`agree`, `differ` or `error`),
`wheel-count`, `group-count`, `report` (JSON path) and `html-report` (HTML path).
A difference or error fails the step. [Keep both reports even on differences](docs/actions.md).
For fully offline checks, provision the standalone file and use
`python -I -S wheelaccord.pyz check -r collected-builds/`.

## How it works

1. Validate wheel identities and Core Metadata. For PyPI, read one sidecar
   per distinct advertised metadata SHA-256 and check its digest.
2. Normalize `Requires-Dist`, `Provides-Extra` and `Requires-Python`.
   Ignore header order, duplicate requirements, package-name spelling
   and unrelated metadata. Preserve marker conditions and significant
   version precision.
3. Group matching wheels. List each difference and the groups that declare
   it. When possible, evaluate two groups in the same synthetic CPython
   environment to illustrate the effect.

**A difference needs review.** Equivalent conditions can be written in
different ways. An agreement cannot establish build completeness, native
compatibility, transitive resolution or runtime behavior. The
[single-report schema](docs/report.schema.json) covers `check` and `pypi`.
The [lock schema](docs/lock.schema.json) includes selection and skip counts.

In a [snapshot of 1,000 PyPI projects](study/), 213 releases had multiple
wheels. Raw metadata hashes differed in 158. Only 11 differed on the three
normalized fields, with no change to active requirements in the sampled
environments. [Explore all 213 reports offline](https://github.com/AtsukiMC/wheelaccord/releases/download/v0.3.1/wheelaccord-study.html).

## When groups differ

For OS-specific dependency differences, prepare a proposal without
editing the original builds.

```sh
wheelaccord fix dist/
wheelaccord fix dist/ --project pyproject.toml -o review.toml
```

The first command previews a shared declaration. The second writes a
new project file on Python 3.11+. The existing static dependencies
must match one build and the differences must split by OS. Ambiguous
conditions, conflicting constraints and unsupported layouts
[require manual review](docs/repair.md). Remove any build-time branch
that would override the change, rebuild every wheel and check again.

Every wheel in the rebuilt sample declares both dependencies. The
installer evaluates the conditions for the target environment.

```toml
[project]
dependencies = [
  "wa-linux-addon==1.0; sys_platform == 'linux'",
  "wa-win-addon==1.0; sys_platform == 'win32'",
]
```

These packages come from the [synthetic replay](examples/lock-replay/).
Some distinctions cannot be expressed by a marker. Review intentional
platform-specific builds before changing them.

[Comparison rules](docs/comparison.md) · [Security](SECURITY.md) ·
[Contributing](CONTRIBUTING.md) · [Changes](CHANGELOG.md) · [MIT license](LICENSE)
