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
mypy --python-version 3.11 src
python -m coverage run --branch --source=wheelaccord -m unittest discover
python -m coverage report --show-missing --fail-under=95
```

On Windows activate with `.venv\Scripts\Activate.ps1`. The runtime tests
need only an installed copy of Wheel Accord. They use synthetic files and
in-memory network responses.

* `src/wheelaccord/local.py` and `pypi.py` read artifacts. Keep input failures
  distinct from successful comparisons.
* `compat.py` matches wheel tags and Python constraints. Test changes
  against both live-search logic with synthetic indexes and offline
  `bundle.py` catalogs. A search result must never imply runtime success.
* `pins.py` and `repair.py` write review copies via `copies.py`. Include
  refusal cases and verify the original input stays byte-identical.
* `lockfile.py` uses `tomllib` on Python 3.11+. Keep previews offline and
  add synthetic tests for selection, hash checks and error messages. Python
  3.10 tests the unsupported-runtime diagnostic and skips TOML cases.
* `metadata.py` normalizes declarations. A normalization change needs both a
  pair that should compare equal and a near miss that must stay distinct.
* `compare.py` groups wheels. `environments.py` and `probes.py` illustrate
  possible consequences. A sample must never decide the verdict.
* `render.py` and `viewer/` produce reports. Check the [single](docs/report.schema.json)
  and [lock](docs/lock.schema.json) schemas
  and test keyboard navigation, small screens and escaping of untrusted data.

## Integration checks

With Chrome installed, run `python tools/check_viewer.py chrome` and
`python tools/check_finder.py chrome`. For a
Playwright-managed browser, install the desired engine with
`python -m playwright install firefox` and run `python tools/check_viewer.py firefox`.
The browser test runs offline.

On Linux x86-64, run the [lockfile experiment](examples/lock-replay/).
It uses the pinned uv version, a new output directory and disposable
environments. Use `--fixtures-only` to prepare the packaging checks
without running uv.

```sh
python examples/lock-replay/replay.py .scratch/replay
python examples/lock-replay/repair_demo.py .scratch/replay
python -m build --no-isolation
python -m pip download --only-binary=:all: --require-hashes --no-deps -r tools/packaging.txt -d .scratch/deps
python tools/build_zipapp.py dist/*.whl .scratch/deps/*.whl dist/wheelaccord.pyz
python tools/verify_artifacts.py dist .scratch/replay .scratch/deps/*.whl
python tools/check_artifact_rejection.py dist .scratch/replay .scratch/deps/*.whl
```

The commands assume a POSIX shell, a fresh `dist/` and exactly one
dependency wheel under `.scratch/deps/`. The verifier checks the wheel
contents and RECORD, the source distribution, licenses, a clean rebuild,
isolated app behavior, JSON schema and HTML resources. When `SHA256SUMS`
is present it must list every other asset exactly once. The rejection
check makes temporary copies to test stale, incomplete and corrupt files.

The [public casebook](examples/pypi/) and [study](study/) use external
data. Re-run them deliberately when inputs or normalization rules change.
Do not update a pinned digest until you understand the difference.

## Pull requests

Include the smallest reproducible case, the behavior before and after,
the checks you ran, and any gaps in platform coverage. Keep dependency
updates separate from behavior changes when practical. The CI workflow
has read-only permissions and never publishes a release.
