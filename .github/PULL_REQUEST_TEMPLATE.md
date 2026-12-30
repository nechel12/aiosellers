## Summary

<!-- Describe the changes and their purpose. -->

## Testing

- [ ] `uv run ruff check .`
- [ ] `uv run ruff format --check .`
- [ ] `uv run mypy aiosellers examples`
- [ ] `uv run python -m scripts.offline_tests -q --cov=aiosellers --cov-branch --cov-report=json:coverage.json`
- [ ] `uv run python scripts/check_coverage.py`
- [ ] `uv build` (if packaging changed)
- [ ] Example run against a test account (if an example changed)

## Checklist

- [ ] Tests added or updated for behavior changes.
- [ ] `README.md` and `README.ru.md` updated for user-visible changes.
- [ ] `CHANGELOG.md` updated under `[Unreleased]`.
- [ ] No secrets, `.env` files, SQLite state files, or build artifacts committed.

Report vulnerabilities through the [security policy](https://github.com/nechel12/aiosellers/security/policy),
not in a public pull request.
