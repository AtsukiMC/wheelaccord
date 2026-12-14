# Security

Please use [private vulnerability reporting](https://github.com/AtsukiMC/wheelaccord/security/advisories/new)
for security-sensitive issues in Wheel Accord. Give the version, command,
expected behavior and a minimal synthetic reproducer. Omit credentials,
private wheels, access tokens, logs containing secrets and personal data.
Use a public issue for routine comparison questions.

## Trust boundaries

* Local mode reads ZIP directories and metadata. It never imports the checked
  packages, runs a build backend or extracts their files. Use a disposable,
  unprivileged job with resource limits for untrusted inputs. Archive parsing
  is not a sandbox. Do not give that job release credentials.
  Restrict recursive checks to a controlled directory of finished builds.
  The reader skips directory links during traversal and rejects symlink
  wheels. Do not allow another process to replace inputs during a check.
* `find`, `pins --fetch` and `bundle --fetch` send normalized project
  names to PyPI. Preview a requirements file with `pins --preview` first.
  `--only` limits the selection. Use public examples and avoid private
  index names. A bundle includes the requested pins as sample input.
  The downloaded finder makes no requests. Review saved summaries and
  copies for private names or comments before sharing them.
* `fix` trusts the requirements declared by the supplied builds as input
  for a proposal. A wheel can name a dependency you never intended to use.
  Inspect each change and its source. Neither `pins` nor `fix` installs
  packages or writes in place. Use a controlled output directory.
* The `pypi` command sends the requested project name to PyPI and retrieves
  metadata from `files.pythonhosted.org`. The index supplies the expected
  SHA-256. This verifies consistency with the index. It does not authenticate
  the author, compare every sidecar against its wheel, or verify code safety.
* `lock --preview` selects public multi-wheel projects offline. Review the
  names before `--fetch`, which contacts PyPI for every selected project.
  A lockfile author controls the names marked as public. The reader never
  follows a lockfile URL and does not send the whole lockfile. It compares
  archive digests to the public index without reading archive contents.
  Skip counts can still reveal details about a project. See the
  [lockfile scope](docs/lockfile.md#scope-and-privacy).
* Reports can expose names of private projects, filenames, versions,
  dependencies, marker strings and hashes. Direct dependency URLs are hashed.
  Review reports and error output before publishing. Local HTML reports have
  embedded assets. Links to GitHub or PyPI open only when followed.
* The [Action](action.yml) uses the runner's Python and pip, downloads the
  pinned `packaging` dependency, and runs a local comparison. Job summaries
  and logs may be public. Pin the Action to a reviewed commit on sensitive
  workflows. Keep inspection separate from publishing.
* The standalone application bundles third-party code and its licenses.
  Verify the release checksum before running it. For an independent check,
  rebuild from the tagged sources using the [contribution guide](CONTRIBUTING.md).
