# Six releases to try

[Download the interactive report](https://github.com/AtsukiMC/wheelaccord/releases/download/v0.2.0/wheelaccord-cases.html)
and open it locally. Choose **Browse 6 releases** to search by name,
version or result. Choose a group to see
its files, expand a filename for the SHA-256 of its metadata, or download
the JSON for the current release.

These are historical observations about specific releases. They do not
imply defects in the current versions, or use of Wheel Accord by the projects.

| Pin | Wheels | Raw metadata hashes | Declaration groups | What to look for |
| --- | ---: | ---: | ---: | --- |
| `openmm==8.3.1` | 16 | 3 | 2 | Two extras missing on macOS |
| `openmm==8.4.0.post2` | 20 | 3 | 2 | Four extras split across two groups |
| `openmm==8.5.0` | 25 | 2 | 1 | Same conditional requirements for every platform |
| `numpy==2.3.2` | 73 | 3 | 1 | Different bytes, identical dependency declarations |
| `gensim==3.8.3` | 27 | 6 | 6 | Different NumPy and SciPy constraints |
| `tensorflow==2.17.0` | 16 | 3 | 3 | Windows delegates to another distribution |

## A report before and after an upstream fix

[uv issue 15876](https://github.com/astral-sh/uv/issues/15876#issuecomment-3293581299)
describes a missing CUDA extra. In OpenMM 8.3.1, the eight macOS wheels
omit `cuda12` and `hip6`. The four Linux wheels and four Windows wheels
declare both. If a universal resolver reads the first group's metadata
when locking for Linux, the CUDA dependency is invisible.

In [OpenMM issue 5203](https://github.com/openmm/openmm/issues/5203),
a user reported the same symptom on 8.4.0.post2. The OpenMM team changed
the [package declarations](https://github.com/openmm/openmm/pull/5207)
and [wheel build](https://github.com/openmm/openmm-build-wheels/commit/d8c75e27413e824a716062c35d04db2c1c9ef48c).
Their [8.5.0 source](https://github.com/openmm/openmm/blob/8.5.0/wrappers/python/setup.py#L159-L162)
uses the same conditions on every platform. For example, the CUDA extra
is declared everywhere and its requirement excludes Darwin via a marker.

```sh
wheelaccord pypi openmm==8.4.0.post2   # exit 1
wheelaccord pypi openmm==8.5.0         # exit 0
```

The project fixed this before Wheel Accord existed. This comparison checks
the published declarations, without testing CUDA, GPU drivers or a resolver.

## Three different interpretations

* **NumPy** illustrates why a byte comparison is too broad. The [uv resolver
  documentation](https://docs.astral.sh/uv/reference/internals/resolver/#metadata-consistency)
  also uses these 73 wheels to explain why an installer might read one file.
* **Gensim** illustrates a constraint change. [uv issue 9283](https://github.com/astral-sh/uv/issues/9283)
  reports a Python 2 constraint being applied on Python 3. Look for
  `numpy<=1.16.1` versus `numpy>=1.11.3` and inspect which wheels carry each.
* **TensorFlow** illustrates why a difference needs human review. The
  [2.17.0 wheels](https://pypi.org/project/tensorflow/2.17.0/#files)
  for Windows use a requirement on `tensorflow-intel`. A comparison of
  direct declarations cannot tell whether the final installed environments
  have equivalent capabilities.

## Rebuild the casebook

From this repository at `v0.2.0`, install the project with
`python -m pip install . packaging==26.4` in a fresh virtual environment.

```sh
python examples/pypi/verify.py wheelaccord-cases.html
```

The script uses the PyPI Simple API and Core Metadata sidecars. It checks
the entire JSON report for each release against a pinned SHA-256, then
writes a new HTML file. Changes to upstream files, metadata formatting,
or the comparison engine may change a digest. Investigate a mismatch with
`wheelaccord pypi NAME==VERSION --format json` before updating the snapshot.
