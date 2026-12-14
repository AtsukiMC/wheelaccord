# Do the wheels in a release agree?

A reproducible snapshot of dependency metadata for frequently downloaded
Python projects. This directory records the sampling rule and code.
The snapshot describes inspected releases. It does not measure adoption of
Wheel Accord or count failed installations.

## Results

Of **1,000 projects**, 28 had no eligible wheels and 759 had one.
The remaining **213 releases** supplied **11,390 wheels**. All 213
comparisons completed, using 439 distinct metadata hashes counted per
release. Data was collected on 13 December 2026 UTC.

| METADATA bytes within a release | Same declarations | Different declarations |
| --- | ---: | ---: |
| One SHA-256 | 55 | 0 |
| Multiple SHA-256s | 147 | 11 |
| Total | 202 | 11 |

**Why compare fields?** Checking for different raw hashes would flag 158
releases. In 147 of those, the three normalized fields agreed. The other
11 illustrate the limits of a structural check.

* Ten NVIDIA packages differed only in whether their `py3` wheels specified
  `Requires-Python: >=3` after normalization. For example,
  [nvidia-cufft 12.5.0.14](https://pypi.org/project/nvidia-cufft/12.5.0.14/#files)
  omits the header on Windows ARM64. That wheel's tag already targets
  Python 3.
* [Magika 1.0.3](https://pypi.org/project/magika/1.0.3/#files) uses different
  ways to express Python version markers. One wheel uses
  `python_version == "3.10"`, while three use
  `python_full_version == "3.10.*"` for the same ONNX Runtime constraint.

For these 11 releases, the [sampled environments](../docs/comparison.md#groups-and-examples)
showed no change in active requirements, extra availability or Python
acceptance. That is limited evidence. It neither proves equivalence nor
estimates the frequency of broken locks across PyPI. See the
[separate lockfile replay](../examples/lock-replay/) for a case where
the choice of metadata changes what gets installed.

## Check the evidence offline

Download both files from [v0.2.0](https://github.com/AtsukiMC/wheelaccord/releases/tag/v0.2.0)
and verify them against `SHA256SUMS`. This is a replay of the original
[v0.1.0 snapshot](https://github.com/AtsukiMC/wheelaccord/releases/tag/v0.1.0)
with a searchable viewer. The JSON Lines file is byte-identical.

* [wheelaccord-study.jsonl](https://github.com/AtsukiMC/wheelaccord/releases/download/v0.2.0/wheelaccord-study.jsonl)
  contains all 1,000 results in rank order. Each completed comparison
  includes the SHA-256 of the CLI's full JSON report.
* [wheelaccord-study.html](https://github.com/AtsukiMC/wheelaccord/releases/download/v0.2.0/wheelaccord-study.html)
  contains the 213 comparisons, with differences listed first. Open it
  locally and select a release to inspect filenames, declarations, hashes
  and links to the underlying metadata.

From the repository root, use Python 3.10+ to check the cohort, totals and
every embedded report against the JSON Lines file. This step uses only
the standard library and does not execute the HTML.

```sh
python study/summarize.py wheelaccord-study.jsonl --html wheelaccord-study.html
```

The published JSON Lines file has SHA-256
`8799d41bb44ba651d60ad23e91939326bff02de14e720abbc334fa5f19d50d4a`.

## Sampling rule

1. Use the first 1,000 rows in the [December 2026 snapshot of Top PyPI
   Packages](https://github.com/hugovk/top-pypi-packages/tree/59933253cae12571f75535600e0cbfe39f02562b)
   by Hugo van Kemenade. Its [query](https://github.com/hugovk/top-pypi-packages/blob/59933253cae12571f75535600e0cbfe39f02562b/clickhouse.py)
   ranks projects by November 2026 download counts from ClickHouse.
   No weighting by downloads. The script checks the input SHA-256.
2. For each PyPI Simple API index, consider non-yanked wheel files uploaded
   **before 2026-12-01 00:00 UTC**. Select the highest PEP 440 version that
   has such a wheel, excluding pre-releases and development versions.
   Count zero or one wheel separately. This can select an older version of
   a project whose latest release has only a source distribution.
3. For releases with at least two eligible wheels, request one Core
   Metadata sidecar per distinct advertised SHA-256 within the release.
   Verify the digest before comparing all eligible wheels. Do not download
   archives, run builds or install the sampled projects.
4. Count a release as differing if any compared field differs after
   normalization. Count lookup, format and validation errors separately.
   Compare the number of distinct raw hashes with the number of declaration
   groups. Both are per-release measures.
5. Exclude incomplete checks from the denominator for declaration results.
   The data reflects current file availability and yank status at collection
   time. It cannot reconstruct deleted files or former yanks.

The case studies linked from the main README are selected examples with
their own versions. They are separate from this sample.

## Repeat the measurement

Use the `v0.1.0` source, Python 3.12 and a fresh virtual environment.
The ranking input is fixed to the [source commit](https://github.com/hugovk/top-pypi-packages/commit/59933253cae12571f75535600e0cbfe39f02562b).
The PyPI indexes are live. A new fetch may see different files.

```sh
python -m pip install . packaging==26.4
mkdir -p .scratch
curl -fL https://raw.githubusercontent.com/hugovk/top-pypi-packages/59933253cae12571f75535600e0cbfe39f02562b/top-pypi-packages.min.json -o .scratch/top.json
python study/measure.py .scratch/top.json .scratch/cache .scratch/results.jsonl --fetch --html .scratch/results.html
python study/summarize.py .scratch/results.jsonl --html .scratch/results.html
```

`--fetch` fills missing cache entries. Budget about 25 minutes and 500 MiB
for a cold run. The script waits one second before each uncached project
index request and allows up to four concurrent metadata requests for one
release. Keep the cache to avoid repeating requests. To replay offline,
omit `--fetch` and choose fresh output paths. Errors appear as `error`
rows, return exit code 2 and suppress the HTML export.
