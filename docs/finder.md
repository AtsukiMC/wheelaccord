# Check wheels without installing Python

[Download wheelaccord-finder.html](https://github.com/AtsukiMC/wheelaccord/releases/download/v0.3.1/wheelaccord-finder.html).
Save the file and open it in a modern browser with JavaScript enabled.
You can disconnect first. The page contains its scripts, styles and data.
There is no upload, account, telemetry or background refresh.

## Try a real example

The page starts with NumPy 1.26.4, pandas 2.2.3 and requests 2.34.2.
For **Windows x64** and **CPython 3.13** the NumPy row has an ×. The
other two have a ✓. There are two ways to continue.

1. Select **3.12** in the table header. All three have matching wheels.
   No edits are necessary if your application supports Python 3.12.
2. Select **3.13** again. Review the proposed upgrade to NumPy 2.1.0.
   Check the box and choose **Save a reviewed copy**. Open
   `requirements.review.txt` and compare it with your original.
   [Test the new environment](pins.md#check-with-your-installer)
   before adopting a major version change.

A ✓ means the file tags and the index's Python requirement matched the
selected profile. An × means no such wheel was found in a known stable
release. A **?** means the name or version is outside the data. No
replacement is inferred from an unknown entry.

## Check your own packages

* Paste a project name to check its latest included stable release.
  **Browse** searches the built-in names and adds the newest included pin.
  A new paste or the first selection replaces the initial example.
* Paste one pip error starting with `ERROR: No matching distribution found for`
  or `ERROR: Could not find a version that satisfies the requirement`.
  Only one package name or exact stable pin can be extracted. The report
  excludes the pasted log. Complex errors need manual interpretation.
* Open or drop one UTF-8 requirements file. Use at most 200 distinct
  projects in 256 KiB, one per line. Supported pins include extras,
  ordinary whitespace and comments. Use numeric release versions with
  optional epoch and `.postN`, such as `1!2.0.post1`.
* Try `numpy>=1.26,<2`. Each column searches the included stable releases
  for a matching wheel. The arrow shows the newest match for the selected
  column. A range with no known release gets a **?**. Use comma-separated
  comparisons with `>=`, `<=`, `>`, `<`, `!=`, `==` or `~=`. Bare names still
  check only the latest included stable release.
* Unsupported lines (markers, URLs, wildcards, hashes, pre-releases and
  continuations) are flagged by line number. Files named by `-r` and `-c`
  are never opened or applied. Check them separately. A partial result
  cannot be saved as a revised file. Duplicate names, invalid encodings
  and oversized inputs stop the check. The CLI `pins` still needs exact pins.
* **Save summary** exports plain text with the package names, versions,
  selected profile and results. Check it for private names before sharing.
  Use the table filter on longer lists to see only unmatched or unknown
  entries. A summary always includes the whole selection.
* A requirements copy is offered only for exact pins, with a proposal
  for every mismatch. Each change must be selected. The page preserves
  the original file's UTF-8 BOM and line endings until you edit the input
  box. Browsers can normalize line endings on edit or paste. Save to a
  separate destination if your browser asks. Never discard hash checking
  or change production pins just to get a matching wheel.

The page uses CPython 3.8.0 through 3.15.0, with 64-bit x86 and ARM
profiles for Windows, macOS 15 and glibc 2.36 Linux. Changing a selector
only changes the lookup. Nothing on the machine is installed or switched.
The [profiles and suggestion order](compatibility.md) match the CLI.
Use `wheelaccord find` for live data or a specific patch version.

## Make a finder for a class or a team

If you know which public packages your readers need, make one small
HTML file. Run this on the machine preparing the material.

```sh
wheelaccord bundle --fetch numpy==1.26.4 pandas==2.2.3 requests==2.34.2 -o workshop.html
```

`--fetch` accepts 1 to 25 unique public names or stable pins. Only the
names are sent to PyPI. The HTML embeds your normalized arguments as
its example and the public stable release history of each project.
The table uses the UTC date at creation. It does not include URLs, wheel
contents or private configuration. Review the selection before sharing.
A successful build returns 0 even when an example pin has no wheel.
Errors return 2. Output paths must be new.

For offline builds, supply a directory of saved
[Simple API JSON documents](https://packaging.python.org/en/latest/specifications/simple-repository-api/).
Name each file `normalized-project-name.json`. Keep other JSON files
out of that directory. The date should describe the collection, not the
day you run the build.

```sh
wheelaccord bundle --index cache/index --as-of 2026-12-13 -o offline.html
```

## What is in the release download?

The v0.3.1 finder combines the 13 December 2026 UTC indexes of
[1,000 sampled PyPI projects](../study/) with 15 additional projects
for chat applications and text processing collected on 14 December.
**988 projects** have eligible data, covering **83,711 stable releases**.
The table excludes malformed releases, pre-release, local and withdrawn files.
The 14,912 releases with zero matches across all 48 profiles include
source-only or older releases. This is a dated sample, not a count of
failed installations or of Wheel Accord users.

The embedded data maps each project to ordered `[version, mask]` pairs.
Bit `targetIndex * 8 + pythonIndex` indicates a match in the corresponding
profile. `sourceDigest` is the SHA-256 of concatenated raw SHA-256 digests
of the source documents in sorted file order. The release manifest also
lists the checksum of the complete HTML. Verify the release checksum
before opening downloaded code.
