# Contributing

Keep changes focused and explain their purpose and tradeoffs in the pull
request description.

## Reporting bugs and requesting features

Use the [GitHub issue forms](https://github.com/nechel12/aiosellers/issues/new/choose).
Include the platform, OS, Python version, installed version
(`python -m pip show aiosellers-nechel12`), and a minimal reproduction with
placeholder credentials. Redact logs and sample responses; report security issues
privately as described in [SECURITY.md](SECURITY.md).

## Development

- Python 3.12+ and [uv](https://docs.astral.sh/uv/).
- A platform account is required only for manual checks. Automated tests use
  test doubles and do not call live APIs.

Run these checks before submitting a change:

```sh
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run mypy aiosellers examples
uv run python -m scripts.offline_tests -q --cov=aiosellers --cov-branch --cov-report=json:coverage.json
uv run python scripts/check_coverage.py
```

For packaging changes, build and inspect the artifacts:

```sh
uv build
```

For changes to an example that calls a live API, verify it with an account
and credentials reserved for testing:

```sh
uv run python examples/ggsel_account.py
```

## Pull requests

- Add or update tests for behavior changes. A bug fix needs a test that fails
  before the change.
- Update `README.md` and `README.ru.md` when user-visible behavior,
  configuration or installation changes.
- Add an entry under `[Unreleased]` in `CHANGELOG.md`.
- Do not commit secrets, `.env` files, SQLite state files, `dist/`, or build
  artifacts.
- With locked dependencies, CI runs Ruff lint and format checks,
  mypy (including examples), and offline pytest on Python 3.12, 3.13, and 3.14.
  CI requires at least 74% line coverage and 51% branch coverage. The GGsel V2
  package also has its own floors of 95% line and 85% branch coverage.
  It also builds and smoke-tests the wheel under Python 3.12.

## Adding a platform adapter

- Put the adapter in `aiosellers/<platform>` with `api`, `raw`, `schemas`,
  `entities`, transport and listener modules, following the existing adapters.
- Implement the `SellerClient` protocol and register the platform in
  `aiosellers/core/capabilities.py` and `aiosellers/core/events.py`.
- Add tests under `tests/` with fake transports; do not require live
  credentials in CI.
- Document the adapter in both READMEs, add an example and a changelog entry.

## Reporting security issues

Follow [SECURITY.md](SECURITY.md). Do not open a public issue with exploit
details or real credentials.

## Releases

See [RELEASING.md](RELEASING.md) and [CHANGELOG.md](CHANGELOG.md).

## Conduct

Be respectful and constructive. Harassment, discrimination, and personal
attacks are not acceptable. By participating, you agree to the
[Code of Conduct](CODE_OF_CONDUCT.md).

## License

By contributing, you agree that your contributions are licensed under
Apache-2.0, the project's license. The project is a fork of
[Zewsic/aiosellers](https://github.com/Zewsic/aiosellers); keep upstream
copyright notices intact.
