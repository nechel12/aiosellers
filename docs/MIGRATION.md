# Migration from upstream aiosellers

The fork retains the `aiosellers` import package and the upstream adapter names.
The **distribution** name is different, but both distributions install the
same import package. Uninstall upstream first or use a separate environment;
do not install both in one environment.

## Install name

| Source | Command |
|---|---|
| PyPI | `pip install aiosellers-nechel12` |
| GitHub | `pip install "git+https://github.com/nechel12/aiosellers.git"` |
| GitHub, pinned | `pip install "git+https://github.com/nechel12/aiosellers.git@<tag-or-commit>"` |
| Upstream (not this fork) | `pip install aiosellers` |

The import package is always:

```python
import aiosellers
```

## Updating from 0.6.0 (next release)

- The new Seller API V2 namespaces do not replace the V1 client. Existing
  V1 methods and listener behavior remain available.
- Use `GGselV2` for V2-only keys; for both APIs use `client.v2` on a
  started V1 client and configure a separate `v2_api_key` if needed.
  An explicit `api_key` takes precedence over environment variables;
  use `GGSEL_V2_API_KEY` for clients configured using the environment.
- Product listings in V1 and V2 fulfillment inventory are distinct. See
  [V2 documentation](GGSEL_V2.md) for IDs and asynchronous operation results.

## Updating from 0.5.0 to 0.6.0

- FunPay `orders.list()` and `finance.transactions()` now return whole server
  pages rather than truncating to a positive limit; use `orders.iter(limit=...)`
  and `finance.iter_transactions(limit=...)` for exact total limits.
- FunPay may raise `MessageDeliveryUncertainError` when a send cannot be matched
  to a receipt. Reconcile against history instead of retrying automatically.
- PlayerOK refuses a second active listener on the same client. Expect
  `PaginationError`, `DealStatusNotConfirmedError` and
  `PartialMessageDeliveryError` when the corresponding operation cannot be
  confirmed. Do not retry a combined message when its photo is already sent.
- GGsel price updates return a task ID and leave cached prices unchanged until
  refreshed; check task status and call `Product.refresh()`.
- Example bots and review handlers now log by default; `--send-replies`
  explicitly enables real chat/review writes. Deal and transaction examples
  no longer change status or cancel operations.
- Keep a single active listener per platform account. If moving the listener
  between workers, stop the old owner before starting the new one. Checkpoints
  remain best effort rather than exactly-once acknowledgements.
- Provision the native TLS binary and set `TLS_LIBRARY_PATH` plus the trusted
  `AIOSELLERS_TLS_SHA256` digest when strict pre-load verification is required
  (see the README).

## Updating to 0.5.0

- For a single-session worker, opt into `hub.stream(error_policy="raise")`
  and catch `aiosellers.AuthError`. For several sessions, use
  `error_policy="yield"` and handle `EventKind.ERROR` by session ID. Replace
  serializers that traverse native events with `HubEvent.to_dict()`.
- Opt into `buffered=False` and persist the event before advancing the hub if
  source checkpoint timing matters. Recovery remains bounded by the platform.
- `state_flush_interval` is opt-in and combines PlayerOK checkpoint writes.
  Leave it at `0` if minimizing the replay window is more important than
  reducing storage writes.
- If PlayerOK WebSockets previously relied on an environment or system proxy,
  set `ws_use_system_proxy=True` or provide an explicit `proxy`.
- PlayerOK downloads larger than 16 MiB require an explicit `max_bytes`.
  Compressed responses that ignore the identity-encoding request are rejected.

## Updating to 0.4.0

- Set `PlayerokClientConfig(include_own=True)` if the application handles the
  seller's own messages. The listener no longer emits them by default.
- Identity-map entries can be evicted once a cache reaches its limit. Set
  `identity_map_limit=None` if the application needs identity to be preserved
  for the entire session.
- Send FunPay text and images separately. Remove `leave_as_unread=True` from
  send calls. FunPay now raises `ValueError` for those unsupported options.
- FunPay `orders.iter(limit=...)` now caps the total number of orders yielded,
  not the number of orders per page.

## What changed in 0.3.0

- `SellerHub.stream()` no longer deadlocks when the consumer leaves the stream
  while the bounded queue is full.
- `Chat.iter_messages()` returns an async iterator. Use it with
  `async for`; do not `await` the method itself.
- `Account.lastItemCreatedAt` accepts `null`, which is required for sellers
  without items.
- Custom PlayerOK and GGsel `base_url` values without a trailing slash are
  normalized.
- `SQLiteStateStore("~/state.db")` expands `~`.
- `stop()` is available on every client.
- GGsel is part of the shared `Platform`/`EventKind`/`SellerHub` model.
- The distribution is `aiosellers-nechel12`; the import package is still
  `aiosellers`.
- CI checks formatting, types, and coverage on Python 3.12, 3.13, and 3.14.

## Upgrade steps

1. Uninstall upstream `aiosellers` before installing the fork, or use a separate
   virtual environment.
2. Install the fork from PyPI or GitHub.
3. Replace any `await chat.iter_messages()` call with `async for message in
   chat.iter_messages():`.
4. A custom `base_url` may now omit the trailing slash.
5. `SQLiteStateStore` expands `~` in the path. Existing relative/absolute paths
   are unchanged.
6. `SellerHub.stream()` early exits are now safe even when the queue is full.
7. Review the [CHANGELOG](../CHANGELOG.md) for the complete list.

## State compatibility

The listener state schema remains at version `1` and uses the following keys:

```text
funpay:{account_id}:listener
playerok:{user_id}:listener
ggsel:{seller_id}:listener
```

`MemoryStateStore` is for tests. `SQLiteStateStore` persists chat cursors,
processed message IDs and order statuses. FunPay state can also contain message
previews; treat the database file as sensitive.

## Need help

Use the [bug report form](https://github.com/nechel12/aiosellers/issues/new/choose)
with the platform, installed package version or Git tag, Python version, and a
minimal reproduction. Do not include API keys, golden keys, access tokens, or
buyer data. Report vulnerabilities through [SECURITY.md](../SECURITY.md).
