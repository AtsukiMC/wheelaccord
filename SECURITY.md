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
* The PyPI command sends the requested project name to PyPI and retrieves
  metadata from `files.pythonhosted.org`. The index supplies the expected
  SHA-256. This verifies consistency with the index. It does not authenticate
  the author, compare every sidecar against its wheel, or verify code safety.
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
