# Wheel Accord

[![CI](https://github.com/AtsukiMC/wheelaccord/actions/workflows/ci.yml/badge.svg)](https://github.com/AtsukiMC/wheelaccord/actions/workflows/ci.yml)
[Download v0.1.0](https://github.com/AtsukiMC/wheelaccord/releases/tag/v0.1.0) ·
[Six worked examples](examples/pypi/) · [PyPI study](study/) · [日本語](README.ja.md)

**Will a universal lock see the same dependencies whichever wheel it reads?**

Wheel Accord compares the dependency declarations in every wheel you give
it for one Python release. Run it on build artifacts before uploading,
or investigate an exact PyPI release without downloading the wheels.

A [universal resolver can read one wheel's metadata](https://docs.astral.sh/uv/reference/internals/resolver/#metadata-consistency)
for multiple platforms. A lockfile can list the right Windows wheel and
still omit the package it needs. [Reproduce that failure and the fix](examples/lock-replay/)
offline with three tiny synthetic packages.

[![OpenMM 8.3.1 report. Eight macOS wheels omit two extras declared by the other eight wheels.](docs/openmm.png)](https://github.com/AtsukiMC/wheelaccord/releases/download/v0.1.0/wheelaccord-cases.html)

[Download the interactive report](https://github.com/AtsukiMC/wheelaccord/releases/download/v0.1.0/wheelaccord-cases.html)
and open it locally. Compare OpenMM 8.3.1 with 8.5.0, where the
[upstream fix](https://github.com/openmm/openmm/pull/5207) makes all 25 wheels agree.
The report includes the actual filenames, metadata hashes, example marker
inputs and links to the public metadata.

In a [study of 1,000 PyPI projects](study/), 213 releases had multiple
wheels. A byte comparison would have flagged 158 of them. Only 11 had
different dependency declarations, and none of those differences changed
the requirements in the sampled environments.
[Inspect all 213 reports offline](https://github.com/AtsukiMC/wheelaccord/releases/download/v0.1.0/wheelaccord-study.html).

## Try it

Requires Python 3.10 or later. Download [wheelaccord.pyz](https://github.com/AtsukiMC/wheelaccord/releases/download/v0.1.0/wheelaccord.pyz)
from the [release](https://github.com/AtsukiMC/wheelaccord/releases/tag/v0.1.0)
and check its SHA-256 against `SHA256SUMS`. This single file includes the
only runtime dependency, [packaging](https://packaging.pypa.io/).

```sh
python wheelaccord.pyz pypi openmm==8.5.0
python wheelaccord.pyz pypi openmm==8.3.1 --format html -o openmm.html
```

The first check returns **0**. The second writes a standalone report and
returns **1** for the known difference. Each output path must be new.

For the `wheelaccord` command, install the wheel in a virtual environment.

```sh
python -m pip install https://github.com/AtsukiMC/wheelaccord/releases/download/v0.1.0/wheelaccord-0.1.0-py3-none-any.whl
```

## Check your release

Collect the wheels from all build jobs in one directory. Check **one
project and one version** at a time. Two distinct wheel filenames are
the minimum for a comparison.

```sh
wheelaccord check dist/
wheelaccord check linux/dist/ windows/dist/ macos/dist/ --format json -o audit.json
wheelaccord pypi numpy==2.3.2 --format markdown
```

| Exit | Result | What it means |
| ---: | --- | --- |
| 0 | `agree` | All supplied wheels agree on the three normalized fields. |
| 1 | `differ` | At least one declaration differs. Review the groups and examples. |
| 2 | Incomplete | Invalid input, fewer than two wheels, failed download, unverifiable data or an output error. |

`check` reads local files offline. It accepts explicit wheel paths and
directories, scans only the immediate directory and ignores source archives.
`pypi` takes an exact pin and checks the non-yanked wheels listed for that
version. Neither command imports or installs the inspected project.

Use `--format text` (default), `json`, `markdown` or `html`. With no
`--output`, the report goes to standard output. The [JSON schema](docs/report.schema.json)
covers both completed results. Errors go to standard error.

### GitHub Actions

With Python 3.10+ and pip available on the runner, add this step **after**
combining the wheels and **before** publication. No repository write
permissions, token inputs or PR comments are needed.

```yaml
- name: Compare wheel dependencies
  id: accord
  uses: AtsukiMC/wheelaccord@v0.1.0
  with:
    path: dist
```

The Action downloads a [hash-pinned packaging wheel](tools/packaging.txt)
to a temporary directory. It writes a job summary and exposes `status`
(`agree`, `differ` or `error`) and `report` (the runner-local path of the
completed JSON report). Differences and errors fail the step. To work
entirely offline, provision the standalone file in advance and run
`python -I -S wheelaccord.pyz check dist/`.

## What to change when the groups differ

Check where the build decides which dependencies to include. If it reads
the build host's OS to choose one dependency, wheels built on different
hosts may disagree. When an environment marker expresses the condition,
ship the same list in every wheel and let the installer evaluate it.

```toml
[project]
dependencies = [
  "wa-linux-addon==1.0; sys_platform == 'linux'",
  "wa-win-addon==1.0; sys_platform == 'win32'",
]
```

These are the synthetic dependencies from the [lock replay](examples/lock-replay/).
A marker cannot encode every wheel distinction. Review intentional
platform-specific packaging before making changes.

## How it works

1. Validate filenames, release identity and Core Metadata. For PyPI, read
   the Simple API and verify one metadata sidecar per distinct advertised
   SHA-256. A missing or mismatched digest stops the check.
2. Normalize `Requires-Dist`, `Provides-Extra` and `Requires-Python`.
   Ignore field order, duplicate requirements, equivalent package spellings
   and unrelated metadata. Preserve marker conditions and significant
   version precision.
3. Group wheels with identical declarations. List every difference and
   the groups that declare it. For common tags, try the same synthetic
   CPython environment against two groups to illustrate the effect.

A difference is a review signal. Equivalent expressions can be written
differently, and a missing field can be redundant for a particular wheel
tag. The examples do not predict a specific resolver's choice. An
`agree` result says nothing about missing builds, native libraries,
transitive resolution or runtime behavior.

See [comparison rules and limits](docs/comparison.md), the
[1,000-project measurement](study/), [security notes](SECURITY.md) and
[contribution guide](CONTRIBUTING.md).

[MIT license](LICENSE)
