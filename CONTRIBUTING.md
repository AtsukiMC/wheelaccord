# Contributing

A useful bug report includes the exact Wheel Accord version, the command,
the expected result, and either a public release pin or minimal synthetic
metadata. For private projects, change identifiers consistently and omit
URLs, hashes and credentials. Follow [SECURITY.md](SECURITY.md) for sensitive
reports.

## Local development

Use a fresh virtual environment with Python 3.12 for the development tools.

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r tools/development.txt -e .
python -m unittest discover -v
ruff check .
ruff format --check .
mypy src tools/*.py study/*.py examples/*/*.py
python -m coverage run --branch --source=wheelaccord -m unittest discover
python -m coverage report --show-missing --fail-under=95
```

On Windows activate with `.venv\Scripts\Activate.ps1`. The runtime tests
need only an installed copy of Wheel Accord. They use synthetic files and
in-memory network responses.

* `src/wheelaccord/local.py` and `pypi.py` read artifacts. Keep input failures
  distinct from successful comparisons.
* `metadata.py` normalizes declarations. A normalization change needs both a
  pair that should compare equal and a near miss that must stay distinct.
* `compare.py` groups wheels. `environments.py` and `probes.py` illustrate
  possible consequences. A sample must never decide the verdict.
* `render.py` and `viewer/` produce reports. Check the [schema](docs/report.schema.json)
  and test keyboard navigation, small screens and escaping of untrusted data.

## Integration checks

With Chrome installed, run `python tools/check_viewer.py chrome`. For a
Playwright-managed browser, install the desired engine with
`python -m playwright install firefox` and run `python tools/check_viewer.py firefox`.
The browser test runs offline.

On Linux x86-64, run the [lockfile experiment](examples/lock-replay/).
It uses the pinned uv version, a new output directory and disposable
environments. Use `--fixtures-only` to prepare the packaging checks
without running uv.

```sh
python examples/lock-replay/replay.py .scratch/replay
python -m build --no-isolation
python -m pip download --only-binary=:all: --require-hashes --no-deps -r tools/packaging.txt -d .scratch/deps
python tools/build_zipapp.py dist/*.whl .scratch/deps/*.whl dist/wheelaccord.pyz
python tools/verify_artifacts.py dist .scratch/replay .scratch/deps/*.whl
```

The commands assume a POSIX shell, a fresh `dist/` and exactly one
dependency wheel under `.scratch/deps/`. The verifier checks the wheel
contents and RECORD, the source distribution, licenses, a clean rebuild,
isolated app behavior, JSON schema and HTML resources.

The [public casebook](examples/pypi/) and [study](study/) use external
data. Re-run them deliberately when inputs or normalization rules change.
Do not update a pinned digest until you understand the difference.

## Pull requests

Include the smallest reproducible case, the behavior before and after,
the checks you ran, and any gaps in platform coverage. Keep dependency
updates separate from behavior changes when practical. The CI workflow
has read-only permissions and never publishes a release.
