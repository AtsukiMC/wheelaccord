# Check wheels from separate build jobs

A comparison belongs between the build matrix and publication. If each job
checks only the wheel it just built, it cannot see a difference on another OS.
Give each job a unique artifact name such as `wheels-linux-x64`. Include
only wheels from the same project and version.

The example below is a job to add under `jobs` on GitHub.com. It assumes
your existing matrix job is called `build` and publishes artifacts named
`wheels-*` in this workflow run.

```yaml
compare:
  needs: build
  runs-on: ubuntu-latest
  permissions:
    contents: read
  steps:
    - uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0 # v7.1.0
      with:
        python-version: "3.12"
    - uses: actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333 # v8.0.2
      with:
        pattern: wheels-*
        path: collected-builds
        merge-multiple: false
    - name: Compare dependencies across platforms
      id: accord
      uses: AtsukiMC/wheelaccord@v0.2.0
      with:
        path: collected-builds
        recursive: "true"
    - name: Keep the reports including on differences
      if: ${{ !cancelled() && steps.accord.outputs.report != '' }}
      uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7.0.2
      with:
        name: wheelaccord
        path: |
          ${{ steps.accord.outputs.report }}
          ${{ steps.accord.outputs.html-report }}
        if-no-files-found: error
        retention-days: 7
```

Keep the artifacts in separate directories. A name collision should fail
the comparison instead of silently replacing a wheel. Have a separate
publication job depend on `compare`. Check that every expected platform
built and uploaded its artifacts. Two matching wheels could still be
a subset of the required builds.

## Outputs

| `status` | Step | `report` / `html-report` | `wheel-count` / `group-count` |
| --- | --- | --- | --- |
| `agree` | Pass | Absolute paths on this runner | Wheels compared / 1 |
| `differ` | Fail | Absolute paths on this runner | Wheels compared / distinct groups |
| `error` | Fail | Empty | Empty |

A runner or bootstrap failure can also leave `status` empty. Treat only
a successful step with `agree` as a pass. The explicit status check
`!cancelled()` lets the upload run after a difference. It leaves the
comparison failure intact. Remove the upload step if the reports should
stay on the runner.

The [composite Action](../action.yml) accepts a directory (`dist` by
default) and a lowercase `recursive` input (`"false"` by default).
It uses Bash, Python 3.10+ and pip to obtain a [pinned dependency](../tools/packaging.txt).
The comparison reads the local files and writes the job summary. It
requires no repository write permissions or token input.

Keep release credentials out of the inspection job. Pin the Action to
a reviewed commit for sensitive workflows and check [what a report can
disclose](../SECURITY.md) before sharing it. For a network-free comparison
with the dependency bundled, provision `wheelaccord.pyz` ahead of time and
run `python -I -S wheelaccord.pyz check -r collected-builds/`.
