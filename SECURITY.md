# Security Policy

## Supported versions

Security fixes are provided for `main` and the latest published
[`aiosellers-nechel12` release on PyPI](https://pypi.org/project/aiosellers-nechel12/)
on a best-effort basis. Older versions and downstream forks are not supported.

## Reporting a vulnerability

Sign in to GitHub and use
[Report a vulnerability](https://github.com/nechel12/aiosellers/security/advisories/new).
Include the affected version or commit, the adapter or component, steps to
reproduce the issue with synthetic test data, and the impact.

Do not report vulnerabilities in public issues or pull requests. Remove real
API keys, golden keys, access tokens, session cookies, personal data, and chat
content even from private reports.

## What to expect

- The target acknowledgement time is seven days.
- The timing of fixes and mitigations depends on severity.
- The project does not offer a bug bounty.
- Reporters may request attribution in a published advisory.

## Scope

In scope:

- Credential handling: FunPay `golden_key`, PlayerOK `access_token`, GGsel
  `api_key`/`seller_id`, V2 API key header, login signing, token caching and refresh.
- Transport security: TLS verification, redirects, retries, rate limiting and
  request signing.
- The PlayerOK download host allowlist and requests to user-supplied URLs.
- Exposure of sensitive data in `MemoryStateStore` or `SQLiteStateStore`.
- Input parsing of platform responses (HTML, JSON, GraphQL, WebSocket frames)
  where malformed data could cause code execution, injection or crashes.
- Packaging, CI workflows and release artifacts.

Out of scope:

- Platform terms of service, rate limits, account bans or API changes.
- Vulnerabilities in FunPay, PlayerOK, GGsel or their websites.
- Vulnerabilities in third-party dependencies. Report them to the corresponding
  upstream project.
- Bots and applications built with the library, including how they store or log
  credentials.
- Social engineering, physical access and denial-of-service against platforms.

## Security model

The library has no server component and no telemetry. Clients use credentials
in memory and send them to their configured endpoints. Treat custom `base_url`,
`ws_url`, and proxy settings as trusted configuration, not as user input.
Use a secret manager or environment variables, and redact logs and tracebacks:
errors may include excerpts of platform responses. For controlled deployments,
provision the official native TLS binary for the target OS/architecture, verify
its SHA-256 against a trusted out-of-band release source, and set
`TLS_LIBRARY_PATH` and `AIOSELLERS_TLS_SHA256` before starting clients. These
are trusted process settings; lock down the binary and parent directories
against writes by untrusted users. Digest verification is optional; without it,
the historical native wrapper downloader may be used. Do not fetch a digest
from the same untrusted source as a binary and treat that as verification.

A configured `StateStore` may persist chat and message IDs, order statuses,
cursors, and, for FunPay, chat message previews. Restrict access to the SQLite
database, its sidecar files, and backups. Use a single active listener owner
per platform account; checkpoint storage does not provide a distributed lock
or a transactional acknowledgement of external actions. Make handlers
idempotent and do not replay arbitrary production handlers against live
platforms as a dry-run.

Local upload paths are unrestricted unless `AIOSELLERS_MEDIA_ROOTS` is set.
Limit it to trusted directories, or use an empty value to disable local paths.
Do not pass arbitrary media paths from untrusted callers.

`PlayerokTransport.download()` restricts downloads to the PlayerOK host
allowlist and uses a separate client without the session cookie. In contrast,
`prepare_image_file()` also accepts user-supplied image URLs;
it resolves every redirect and rejects private, loopback, link-local and other
non-public addresses, but callers should still validate untrusted URLs before
passing them. The TLS library performs its own DNS resolution, so a hostname
that changes between the check and the request remains outside the library's
control; use an allowlist at the application boundary when URLs are untrusted.

V2 uses a separate HTTPS client with redirect following and system proxy
discovery disabled. An explicit proxy and custom HTTPS endpoints are trusted
configuration. Store the API key separately if its V2 permissions differ
from V1. Stock values, chat data and attachment URLs are sensitive; do not
log entire response models or validation details. GET retries are bounded;
write outcomes may be uncertain and are never retried automatically.

## Safe harbor

Good-faith research on your own accounts and infrastructure is welcome. Do not
test against other people's accounts, do not access data you do not own, and
follow applicable law.
