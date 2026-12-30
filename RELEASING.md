# Releasing

The release workflow builds distribution artifacts for version tags and manual
dispatches. Manual dispatch builds without publishing by default. Publishing
requires a verified signed release tag `vX.Y.Z` matching the package version,
explicit publication enablement, and configured Trusted Publishing.

1. **Prepare**
   - Update `CHANGELOG.md`: move `[Unreleased]` items under the new version and
     add the release date.
   - Bump `version` in `pyproject.toml` and run `uv lock` so `uv.lock` matches.
   - Run `uv run ruff check .`, `uv run ruff format --check .`,
     `uv run mypy aiosellers examples`, and the offline coverage checks:
     `uv run python -m scripts.offline_tests -q --cov=aiosellers --cov-branch --cov-report=json:coverage.json`
     followed by `uv run python scripts/check_coverage.py`.

2. **Verify locally**
   - `uv build`
   - Inspect `dist/`: the wheel must contain `aiosellers/`, `py.typed` and the
     metadata must point at this fork (`aiosellers-nechel12`) and include
     LICENSE and NOTICE.
   - Install the wheel in a clean environment and import every adapter:

```sh
python -m venv /tmp/aiosellers-check
/tmp/aiosellers-check/bin/pip install dist/*.whl
/tmp/aiosellers-check/bin/python -I -c "from aiosellers import FunPay, Playerok, GGsel, SellerHub"
```

On Windows, use a temporary directory and the `Scripts\python.exe` /
`Scripts\pip.exe` paths instead.

3. **Publish on GitHub**
   - Commit and push `main`; wait for CI.
   - Create and verify a signed annotated tag (see [Signed tags](#signed-tags)),
     then push it: `git push origin vX.Y.Z`.
   - Create a GitHub Release for the existing tag with the changelog notes.
     A tag or a successful PyPI publish does not create a GitHub Release.

4. **PyPI**
   - The distribution is `aiosellers-nechel12`; the import package remains
     `aiosellers`. The name `aiosellers` on PyPI belongs to the upstream project.
   - Configure [Trusted Publishing](https://docs.pypi.org/trusted-publishers/)
     for the `nechel12/aiosellers` repository, workflow `publish.yml`, environment
     `pypi`.
   - Set the GitHub repository variable `PYPI_PUBLISH=true` when the publisher is
     configured. The tag workflow requires a matching, signed version tag;
     without publication enablement, it builds and checks the artifacts without
     publishing.
   - Verify the published version on PyPI and the README badges.

5. **Rollback**
    - Install a previously published version from PyPI or pin an earlier Git tag.

## Signed tags

Release tags `v0.3.3`, `v0.3.4` and `v0.5.0` were signed with the SSH key published in
`docs/release-signing-key.pub` (fingerprint
`SHA256:9nn6n/ESaUSqHp5rXqGsQ8JC/xzmLpacaAppN2etg/E`). The private key is kept
outside the repository and is never used for repository access. The published
tags `v0.3.5`–`v0.3.7` are unsigned. Sign and verify new release tags rather
than replacing existing published tags.

Before pushing the tag, decide whether to publish to PyPI. A push of a matching
signed version tag publishes automatically when the repository variable
`PYPI_PUBLISH` is `true` and Trusted Publishing is available. If only a GitHub
Release is intended, confirm the variable is unset or false first.

Create a signed tag on the checked-out, tested release commit on `main`
without changing the repository configuration:

```sh
git -c gpg.format=ssh -c user.signingkey="$HOME/.ssh/aiosellers-release" \
  tag -s vX.Y.Z -m "vX.Y.Z"
```

Verify it locally:

```sh
allowed_signers=$(mktemp)
printf '%s %s\n' 'aiosellers-release' "$(cat docs/release-signing-key.pub)" \
  > "$allowed_signers"
git -c "gpg.ssh.allowedSignersFile=$allowed_signers" verify-tag vX.Y.Z
```

GitHub marks the tag as Verified after the public key is added under
**Settings → SSH and GPG keys → New SSH key → Signing Key**.

## PyPI name

`aiosellers-nechel12` is the distribution name; `aiosellers` remains the import
package. Do not install the fork and the upstream distribution in the same
environment because both install the same import package.

## Versioning

The project follows semantic versioning while pre-1.0: breaking changes bump the
minor version, fixes and additions bump the patch version.
