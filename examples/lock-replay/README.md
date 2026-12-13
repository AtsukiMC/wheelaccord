# When a lock lists both wheels and still misses a dependency

The Linux wheel of `wa-kernel==1.0` needs `wa-linux-addon`. The Windows
wheel needs `wa-win-addon`. If each build writes just its own requirement,
a universal lock can record *both* wheel filenames and only *one* add-on.
This is a concrete consequence of [uv's metadata consistency assumption](https://docs.astral.sh/uv/reference/internals/resolver/#metadata-consistency).

## Reproduce it

Run from the repository root with Python 3.10+ on x86-64 Linux. Install
the pinned [uv build](https://pypi.org/project/uv/0.13.15/) in an active
virtual environment if needed. Only this setup step needs network access.

```sh
python -m pip install 'uv==0.13.15'
python examples/lock-replay/replay.py .scratch/replay
```

Choose a fresh output directory on every run. The script builds tiny
metadata-only wheels with the standard library. It runs `uv lock` offline
against those files, then `uv sync --frozen` in a fresh temporary environment
for each target. It reads the installed versions with `uv pip freeze` and
checks the target wheel's requirements with `uv pip check`. It deletes the
environments and leaves the wheels, projects and lockfiles for inspection.

CPython 3.10.14 and 3.12.3 produced identical wheels and locks on x86-64
Linux. The Windows result uses `--python-platform x86_64-pc-windows-msvc`
for package selection and metadata checks. No code ran on Windows.

```text
Case    Target Installed             Required              uv pip check
broken  linux  wa-linux-addon==1.0   wa-linux-addon==1.0   0
broken  win32  wa-linux-addon==1.0   wa-win-addon==1.0     1
fixed   linux  wa-linux-addon==1.0   wa-linux-addon==1.0   0
fixed   win32  wa-win-addon==1.0     wa-win-addon==1.0     0
```

The last column is the actual check exit code. The script expects exactly
one missing requirement in the broken case and zero in the fixed case.
Either platform can lose its add-on if the resolver chooses the other
wheel's metadata. The script checks the diagnostic for the missing package.

## Check the release before upload

With Wheel Accord installed, compare **only** the two wheels of the same
release in each `dist/` directory. The separate `support/` directory holds
the two synthetic add-ons.

```sh
wheelaccord check .scratch/replay/broken/dist  # differences expected
wheelaccord check .scratch/replay/fixed/dist
```

To generate the wheels alone without uv, use
`python examples/lock-replay/replay.py --fixtures-only .scratch/replay`
in place of the full replay.

The fix in this example is to publish **both** [environment markers](https://packaging.python.org/en/latest/specifications/dependency-specifiers/#environment-markers)
in **each** wheel. Compare the `wa-kernel` dependencies in
`broken/uv.lock` and `fixed/uv.lock` after a full run.

```text
Requires-Dist: wa-linux-addon==1.0; sys_platform == "linux"
Requires-Dist: wa-win-addon==1.0; sys_platform == "win32"
```

These markers express the intended OS split. Other wheel differences, such
as an accelerator runtime, may require a different packaging design.
