# Replace build-time OS checks with dependency markers

If a Linux build records only its Linux dependency and a Windows build
records only its Windows dependency, a resolver that reads one wheel can
miss the other package. `wheelaccord fix` proposes one dependency list
for every wheel. The installer evaluates each
[environment marker](https://packaging.python.org/en/latest/specifications/dependency-specifiers/#environment-markers)
for the target environment.

**Review the cause before adopting the proposal.** Use the complete set of
trusted builds for one release. A missing requirement can be a build
mistake, and a wheel can name a package you never intended to install.
The command runs offline. It never changes a wheel, invokes a build
backend or installs the dependencies.

## Preview a repair

With Wheel Accord installed, run `wheelaccord fix dist/`. Supply multiple
paths or use `-r` for nested build directories, just as with
[`check`](comparison.md#inputs). For a reproducible example, run these
commands from the repository root with Python 3.10+ and a new directory.

```sh
python examples/lock-replay/replay.py --fixtures-only .scratch/repair-example
wheelaccord fix .scratch/repair-example/broken/dist
```

The preview prints TOML comments with the assumptions and rebuild steps,
followed by this [project dependency field](https://packaging.python.org/en/latest/specifications/pyproject-toml/#dependencies-optional-dependencies).

```toml
[project]
dependencies = [
    "wa-linux-addon==1; sys_platform == 'linux'",
    "wa-win-addon==1; sys_platform == 'win32'",
]
```

If your project already has a `[project]` table, copy just the
`dependencies` entry. The preview uses normalized names and versions.
For example, `==1` matches `1.0`.

## Write a review copy

Python 3.11+ can also apply the proposal to an existing static
`pyproject.toml`. To try it, save the following as
`.scratch/repair-example/wa-kernel.toml`. This example starts from the
Linux wheel's dependencies. The file at `broken/pyproject.toml` belongs
to the consuming application, `wa-app`, and cannot serve as the source
for `wa-kernel`.

```toml
[project]
name = "wa-kernel"
version = "1.0"
dependencies = [
    "wa-linux-addon==1.0",
]
```

```sh
wheelaccord fix .scratch/repair-example/broken/dist --project .scratch/repair-example/wa-kernel.toml -o .scratch/repair-example/repaired.toml
```

Use `--project` and `-o` together. The destination must be new. The copy
keeps the original requirement's spelling (`==1.0`), appends its marker,
and adds the Windows requirement. It preserves the original order,
quotes, line endings and unrelated settings. Wheel Accord parses the copy
again and checks that only `project.dependencies` changed before writing.
Treat the copy as private if the project contains private settings.

A successful preview or copy returns **0**. This says only that a
proposal was produced. A refusal or input/output error returns **2**.
An interrupted write may leave an incomplete copy. Always check the exit
code and inspect the diff.

## When a proposal is possible

* The local wheels must differ. Each wheel must target one recognized
  OS. Linux, including manylinux and musllinux, maps to `linux`, macOS to
  `darwin` and Windows to `win32`. A platform tag of `any` is ambiguous.
* All wheels for the same OS must agree. The operating systems must
  share at least one interpreter, ABI and CPU combination. For example,
  Linux x86-64 and Windows AMD64 with the same CPython and ABI tags can
  qualify. Linux x86-64 and Windows ARM64 alone cannot. The check uses
  common Python 3 and CPython 3 [wheel tags](https://packaging.python.org/en/latest/specifications/platform-compatibility-tags/).
  It does not prove that a given interpreter can install the wheels.
* The wheels must agree on `Requires-Python` and declare no project
  extras. Existing markers, direct URLs, arbitrary equality (`===`),
  self-dependencies and different constraints or requested extras for
  the same dependency require manual review.
* A dependency present on every observed OS stays unconditional.
  A dependency present on a subset gets a `sys_platform` condition,
  joined with `or` if needed. For a missing OS, **only unconditional
  dependencies apply**. Confirm that this is what you want.
* A copy also requires a regular UTF-8 file with a static project name,
  version and dependency list. The identity and Python requirement
  must match the wheels, including an omitted Python requirement.
  After normalization, the dependency list must match one observed
  group without duplicates. Dynamic identity, dynamic dependency or
  Python fields and optional dependencies are unsupported.
* Use a literal `[project]` table and `dependencies = [...]` array of
  plain single- or double-quoted strings. The array may span lines.
  Internal comments, escaped strings and multiline string literals
  require a manual edit. Input and copy are limited to 2 MiB each.
  The [metadata limits](comparison.md#resource-limits) also apply to
  the proposed declarations.

## Verify the result

Review the new requirements on **every** supported target. Remove any
build-time logic that still selects dependencies by host OS. Rebuild
all wheels into a fresh directory and run `wheelaccord check` on the
result. Regenerate the consumer lock and test installations on each
target. Agreement alone cannot establish that a runtime dependency
is correct or complete.

For the sample above, run the following command to build a synthetic
wheel pair from a fresh repair and compare it with the manual fix.

```sh
python examples/lock-replay/repair_demo.py .scratch/repair-example --skip-uv
```

The [full offline replay](../examples/lock-replay/#rebuild-from-a-wheel-accord-repair)
also checks which add-ons uv selects for Linux and Windows.
