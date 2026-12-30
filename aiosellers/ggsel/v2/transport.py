"""HTTP client for GGsel Seller API V2 with isolated, header-based authentication."""

from __future__ import annotations

import asyncio
import math
import os
import re
from collections.abc import Mapping
from typing import Any

import httpx

from ...core.exceptions import ConfigurationError
from ...core.retry import retry_after_seconds
from ..core.exceptions import RateLimitedError, TransientRequestError, UnauthorizedError
from .config import GGselV2Config
from .exceptions import V2NotFoundError, V2RequestError, V2ResponseError, V2UncertainWriteError
from .types import JsonObject

QueryValue = str | int | float | bool | None
_RETRYABLE = frozenset({500, 502, 503, 504})
_MAX_RETRY_DELAY = 30.0
_MAX_READ_ATTEMPTS = 3
_CODE = re.compile(r"[A-Za-z0-9_]{1,100}")
_PATH = re.compile(r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*")
_METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE"})


def _codes(body: Any) -> tuple[str, ...]:
    if not isinstance(body, dict) or not isinstance(body.get("errors"), list):
        return ()
    return tuple(
        error["code"]
        for error in body["errors"]
        if isinstance(error, dict)
        and isinstance(error.get("code"), str)
        and _CODE.fullmatch(error["code"])
    )


def _api_url(base_url: str) -> str:
    try:
        url = httpx.URL(base_url)
    except httpx.InvalidURL:
        raise ConfigurationError("Invalid GGsel V2 base URL") from None
    if url.scheme != "https" or not url.host or url.userinfo or url.query or url.fragment:
        raise ConfigurationError(
            "GGsel V2 requires a trusted HTTPS base URL without credentials or query"
        )
    base = str(url).rstrip("/")
    if not base.endswith("/api_sellers/v2"):
        base += "/api_sellers/v2"
    return base + "/"


def _safe_key(config: GGselV2Config) -> str:
    key = config.api_key
    if key is None:
        key = os.getenv("GGSEL_V2_API_KEY") or os.getenv("GGSEL_API_KEY")
    if not isinstance(key, str) or not key or any(not 33 <= ord(c) <= 126 for c in key):
        raise ConfigurationError("Provide a GGsel V2 API key with visible ASCII characters.")
    return key


class V2Transport:
    """Use Authorization: <API key>; no V1 login, token query, or seller ID.

    GET retries are bounded. No automatic retry of any mutation, including
    POST requests which compute data. Redirects and system proxy discovery
    are disabled, because the header contains a credential.
    """

    def __init__(
        self,
        config: GGselV2Config,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._config = config
        self._http_transport = transport
        self._client: httpx.AsyncClient | None = None
        self._lock = asyncio.Lock()

    async def start(self) -> None:
        async with self._lock:
            if self._client is not None:
                return
            key = _safe_key(self._config)
            base_url = _api_url(self._config.base_url)
            timeout = self._config.request_timeout
            if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
                raise ConfigurationError("GGsel V2 request_timeout must be positive and finite")
            try:
                self._client = httpx.AsyncClient(
                    base_url=base_url,
                    headers={
                        "Accept": "application/json",
                        "Authorization": key,
                        "locale": self._config.locale,
                        "User-Agent": self._config.user_agent or "aiosellers-ggsel-v2",
                    },
                    timeout=timeout,
                    proxy=self._config.proxy,
                    follow_redirects=False,
                    trust_env=False,
                    transport=self._http_transport,
                )
            except (ValueError, httpx.HTTPError):
                raise ConfigurationError("Invalid GGsel V2 HTTP client settings") from None

    async def close(self) -> None:
        async with self._lock:
            client, self._client = self._client, None
            if client is not None:
                await client.aclose()

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, QueryValue] | None = None,
        json_body: Any = None,
        expected: int | tuple[int, ...] = 200,
        headers: Mapping[str, str] | None = None,
    ) -> JsonObject | None:
        method = method.upper()
        if method not in _METHODS or not isinstance(path, str) or not _PATH.fullmatch(path):
            raise ValueError("Expected a V2 relative API endpoint and a supported HTTP method")
        if headers and any(name.lower() not in {"locale", "idempotency-key"} for name in headers):
            raise ValueError("V2 per-request headers may only specify locale or Idempotency-Key")

        expected_statuses = (expected,) if isinstance(expected, int) else expected
        await self.start()
        client = self._client
        if client is None:
            raise RuntimeError("GGsel V2 transport closed")
        attempts = _MAX_READ_ATTEMPTS if method == "GET" else 1
        query = {key: value for key, value in (params or {}).items() if value is not None}
        for attempt in range(attempts):
            try:
                response = await client.request(
                    method, path, params=query, json=json_body, headers=headers
                )
            except httpx.TransportError:
                if method != "GET":
                    raise V2UncertainWriteError(
                        "GGsel V2 mutation was not confirmed; reconcile before retry"
                    ) from None
                if attempt + 1 == attempts:
                    raise TransientRequestError("GGsel V2 network request failed") from None
                await asyncio.sleep(min(2**attempt * 0.5, _MAX_RETRY_DELAY))
                continue

            status = response.status_code
            if status in expected_statuses:
                if status == 204:
                    if response.content:
                        raise V2ResponseError(
                            "GGsel V2 returned unexpected data for HTTP 204", status_code=status
                        )
                    return None
                try:
                    body = response.json()
                except ValueError:
                    raise V2ResponseError(
                        "GGsel V2 returned invalid JSON; operation result is not confirmed",
                        status_code=status,
                    ) from None
                if not isinstance(body, dict) or body.get("errors"):
                    raise V2ResponseError(
                        "GGsel V2 response did not confirm the operation",
                        status_code=status,
                        codes=_codes(body),
                    )
                return body

            delay = retry_after_seconds(response.headers.get("Retry-After"))
            if status == 429:
                if attempt + 1 < attempts and (delay is None or delay <= _MAX_RETRY_DELAY):
                    await asyncio.sleep(delay if delay is not None else 0.5 * 2**attempt)
                    continue
                raise RateLimitedError("GGsel V2 rate limit exceeded", retry_after=delay)
            if status in _RETRYABLE and attempt + 1 < attempts:
                if delay is None or delay <= _MAX_RETRY_DELAY:
                    await asyncio.sleep(delay if delay is not None else 0.5 * 2**attempt)
                    continue
            if 200 <= status < 300:
                raise V2ResponseError(
                    "GGsel V2 returned an undocumented success status; reconcile before retry",
                    status_code=status,
                )
            if status in {401, 403}:
                raise UnauthorizedError("GGsel V2 rejected the API key or permission")
            if status >= 500:
                if method != "GET":
                    raise V2UncertainWriteError(
                        "GGsel V2 mutation failed to return confirmation; reconcile before retry",
                        status_code=status,
                    )
                raise TransientRequestError(f"GGsel V2 read failed (HTTP {status})")
            try:
                codes = _codes(response.json())
            except ValueError:
                codes = ()
            if status == 404:
                raise V2NotFoundError(
                    "GGsel V2 resource not found", status_code=status, codes=codes
                )
            raise V2RequestError(
                f"GGsel V2 request failed (HTTP {status})", status_code=status, codes=codes
            )
        raise RuntimeError("Unreachable retry state")
