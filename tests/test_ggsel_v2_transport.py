"""Offline integration tests through the public V2 entry points."""

from __future__ import annotations

import os
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from aiosellers import ConfigurationError, GGsel, GGselClientConfig, GGselV2, GGselV2Config
from aiosellers.ggsel.core.exceptions import (
    RateLimitedError,
    TransientRequestError,
    UnauthorizedError,
)
from aiosellers.ggsel.v2 import (
    V2NotFoundError,
    V2RequestError,
    V2ResponseError,
    V2UncertainWriteError,
)
from aiosellers.ggsel.v2.transport import V2Transport

_PAGE = {
    "data": [],
    "pagination": {"page": 1, "limit": 100, "has_next_page": False, "has_previous_page": False},
}


def mock_transport(response, config=None):
    requests = []

    async def handler(request):
        requests.append(request)
        return response(request) if callable(response) else response

    return V2Transport(
        config or GGselV2Config(api_key="synthetic-key"),
        transport=httpx.MockTransport(handler),
    ), requests


def run(operation):
    # The existing project deliberately uses the stdlib asyncio runner for
    # unit tests, so no additional pytest-asyncio dependency is needed.
    import asyncio

    return asyncio.run(operation())


def test_public_v2_only_key_does_not_login():
    async def test():
        client = GGselV2()
        transport, calls = mock_transport(httpx.Response(200, json=_PAGE), GGselV2Config())
        # Replace the transport's network backend without replacing API façade
        # objects, so the real public methods exercise the actual client.
        client._transport._http_transport = transport._http_transport
        with patch.dict(os.environ, {"GGSEL_V2_API_KEY": "v2-only"}, clear=True):
            async with client:
                assert not calls
                result = await client.offers.list()
                assert result.data == []
        assert client._transport._client is None
        assert len(calls) == 1
        assert calls[0].method == "GET"
        assert calls[0].url.path == "/api_sellers/v2/offers"
        assert calls[0].headers["Authorization"] == "v2-only"
        assert "token" not in calls[0].url.params
        assert calls[0].headers["locale"] == "ru"

    run(test)


def test_combined_v1_v2_separate_credentials_and_close():
    async def test():
        client = GGsel(
            GGselClientConfig(api_key="v1-fixture", seller_id=123, v2_api_key="v2-fixture")
        )
        v1 = AsyncMock()
        v1.seller_id = 123
        transport, calls = mock_transport(httpx.Response(200, json=_PAGE))
        client.v2._transport._http_transport = transport._http_transport
        with patch("aiosellers.ggsel.ggsel.GGselTransport", return_value=v1) as make_v1:
            async with client:
                v1.login.assert_awaited_once()
                assert not calls
                assert (await client.v2.offers.list()).data == []
            v1.close.assert_awaited_once()
            assert make_v1.call_args.kwargs["api_key"] == "v1-fixture"
        assert calls[0].headers["Authorization"] == "v2-fixture"
        assert client.v2._transport._client is None
        assert "v2-fixture" not in repr(client._config)
        assert "v1-fixture" not in repr(client._config)

    run(test)


@pytest.mark.parametrize(
    "explicit,override,expected_key",
    [
        ("seller-one", None, "seller-one"),
        ("seller-two", None, "seller-two"),
        ("seller-one", "seller-one-v2", "seller-one-v2"),
        (None, None, "environment-v2"),
    ],
)
def test_explicit_account_credentials_override_global_v2_key(explicit, override, expected_key):
    async def test():
        with patch.dict(
            os.environ, {"GGSEL_API_KEY": "environment-v1", "GGSEL_V2_API_KEY": "environment-v2"}
        ):
            client = GGsel(GGselClientConfig(api_key=explicit, v2_api_key=override, locale="EN-US"))
            transport, calls = mock_transport(httpx.Response(200, json=_PAGE))
            client.v2._transport._http_transport = transport._http_transport
            try:
                assert (await client.v2.offers.list()).data == []
                assert calls[0].headers["Authorization"] == expected_key
                assert calls[0].headers["locale"] == "en"
            finally:
                await client.close()

    run(test)


def test_combined_client_closes_both_transports_if_listener_cleanup_fails():
    async def test():
        from unittest.mock import Mock

        client = GGsel(GGselClientConfig(api_key="v1-fixture", seller_id=123))
        v1 = AsyncMock()
        v1.seller_id = 123
        transport, calls = mock_transport(httpx.Response(200, json=_PAGE))
        client.v2._transport._http_transport = transport._http_transport
        listener = Mock()
        listener.control.aclose = AsyncMock(side_effect=RuntimeError("listener failed"))
        with patch("aiosellers.ggsel.ggsel.GGselTransport", return_value=v1):
            await client.start()
            assert (await client.v2.offers.list()).data == []
            client._listeners.add(listener)
            with pytest.raises(RuntimeError, match="listener failed"):
                await client.close()
        assert len(calls) == 1
        listener.control.stop.assert_called_once()
        v1.close.assert_awaited_once()
        assert client.v2._transport._client is None
        assert client._transport is None

    run(test)


def test_standalone_key_fallback_and_reopen():
    async def test():
        transport, calls = mock_transport(httpx.Response(204), GGselV2Config())
        with patch.dict(os.environ, {"GGSEL_API_KEY": "fixture"}, clear=True):
            assert (
                await transport.request(
                    "POST", "offers/12/products", json_body={"products": []}, expected=204
                )
                is None
            )
            await transport.close()
            assert await transport.request("POST", "offers/12/products", expected=204) is None
            assert len(calls) == 2 and calls[0].headers["Authorization"] == "fixture"
            await transport.close()

    run(test)


@pytest.mark.parametrize(
    "config",
    [
        GGselV2Config(api_key=""),
        GGselV2Config(api_key="a\nb"),
        GGselV2Config(api_key="fixture", base_url="http://example.invalid"),
        GGselV2Config(api_key="fixture", base_url="https://a:b@example.invalid"),
        GGselV2Config(api_key="fixture", base_url="https://example.invalid/?secret=x"),
        GGselV2Config(api_key="fixture", request_timeout=0),
    ],
)
def test_invalid_config_never_contacts_endpoint(config):
    async def test():
        transport, calls = mock_transport(httpx.Response(200, json={}), config)
        with pytest.raises(ConfigurationError):
            await transport.start()
        assert not calls

    run(test)


@pytest.mark.parametrize(
    "path",
    [
        "https://example.invalid",
        "//example.invalid",
        "../offers",
        "/offers",
        "offers?key=x",
        "offers/%2F",
    ],
)
def test_relative_endpoint_guard(path):
    async def test():
        transport, calls = mock_transport(httpx.Response(200, json={}))
        with pytest.raises(ValueError):
            await transport.request("GET", path)
        assert not calls

    run(test)


def test_redirect_and_credential_header_guard():
    async def test():
        transport, calls = mock_transport(
            httpx.Response(302, headers={"Location": "https://example.invalid"})
        )
        try:
            with pytest.raises(ValueError):
                await transport.request("GET", "offers", headers={"Authorization": "other"})
            assert not calls
            with pytest.raises(V2RequestError) as err:
                await transport.request("GET", "offers")
            assert err.value.status_code == 302 and len(calls) == 1
        finally:
            await transport.close()

    run(test)


def test_query_json_header_and_expected_codes_are_separate():
    async def test():
        transport, calls = mock_transport(httpx.Response(201, json={"data": {}}))
        try:
            result = await transport.request(
                "POST",
                "chats/5/messages",
                params={"filter[x]": False, "not_sent": None},
                headers={"Idempotency-Key": "fixture-command", "locale": "en"},
                json_body={"text": "synthetic", "optional": None},
                expected=(200, 201),
            )
            assert result == {"data": {}}
            req = calls[0]
            assert req.url.params["filter[x]"] == "false" and "not_sent" not in req.url.params
            assert req.headers["Idempotency-Key"] == "fixture-command"
            assert req.headers["locale"] == "en"
            import json

            assert json.loads(req.content) == {"text": "synthetic", "optional": None}
        finally:
            await transport.close()

    run(test)


def test_read_transient_retries_bounded_and_honors_rate_limit():
    async def test():
        replies = iter(
            [
                httpx.Response(429, headers={"Retry-After": "0"}),
                httpx.Response(503),
                httpx.Response(200, json={"data": []}),
            ]
        )
        transport, calls = mock_transport(lambda req: next(replies))
        try:
            with patch(
                "aiosellers.ggsel.v2.transport.asyncio.sleep", new_callable=AsyncMock
            ) as sleep:
                assert await transport.request("GET", "offers") == {"data": []}
                assert len(calls) == 3 and sleep.await_count == 2
                assert sleep.await_args_list[0].args == (0.0,)
        finally:
            await transport.close()

    run(test)


@pytest.mark.parametrize(
    "method,status,error",
    [
        ("POST", 503, V2UncertainWriteError),
        ("PATCH", 429, RateLimitedError),
        ("DELETE", 429, RateLimitedError),
        ("PUT", 502, V2UncertainWriteError),
        ("GET", 401, UnauthorizedError),
        ("GET", 403, UnauthorizedError),
        ("GET", 404, V2NotFoundError),
    ],
)
def test_mutations_and_definitive_errors_do_not_retry(method, status, error):
    async def test():
        transport, calls = mock_transport(
            httpx.Response(status, json={"errors": [{"code": "NOT_FOUND"}]})
        )
        try:
            with pytest.raises(error):
                await transport.request(method, "offers")
            assert len(calls) == 1
        finally:
            await transport.close()

    run(test)


def test_read_long_retry_after_and_repeated_network_failure():
    async def test():
        transport, calls = mock_transport(httpx.Response(429, headers={"Retry-After": "500"}))
        try:
            with pytest.raises(RateLimitedError) as err:
                await transport.request("GET", "offers")
            assert err.value.retry_after == 500 and len(calls) == 1
        finally:
            await transport.close()

        def fail(req):
            raise httpx.ConnectError("synthetic-private-exception", request=req)

        transport, calls = mock_transport(fail)
        try:
            with patch("aiosellers.ggsel.v2.transport.asyncio.sleep", new_callable=AsyncMock):
                with pytest.raises(TransientRequestError) as err:
                    await transport.request("GET", "offers")
                assert len(calls) == 3 and "synthetic-private" not in str(err.value)
                with pytest.raises(V2UncertainWriteError):
                    await transport.request("POST", "offers")
                assert len(calls) == 4
        finally:
            await transport.close()

    run(test)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, content=b"not json"),
        httpx.Response(200, json=[]),
        httpx.Response(
            200, json={"errors": [{"code": "INVALID", "description": "synthetic-secret"}]}
        ),
    ],
)
def test_bad_success_is_not_acknowledged(response):
    async def test():
        transport, calls = mock_transport(response)
        try:
            with pytest.raises(V2ResponseError) as err:
                await transport.request("POST", "offers")
            assert "synthetic-secret" not in str(err.value)
            assert len(calls) == 1
        finally:
            await transport.close()

    run(test)


def test_error_code_metadata_preserved_without_raw_body():
    async def test():
        transport, calls = mock_transport(
            httpx.Response(
                422,
                json={
                    "errors": [
                        {"code": "INVALID", "description": "test-key-not-for-logs"},
                        {"code": "not a valid code"},
                    ]
                },
            )
        )
        try:
            with pytest.raises(V2RequestError) as err:
                await transport.request("PATCH", "offers/12")
            assert err.value.status_code == 422 and err.value.codes == ("INVALID",)
            assert "test-key-not-for-logs" not in str(err.value)
            assert len(calls) == 1
        finally:
            await transport.close()

    run(test)


def test_v2_models_do_not_show_known_sensitive_message_and_stock_fields():
    from pydantic import ValidationError

    from aiosellers.ggsel.v2.chats import ChatBuyer, ChatMessage
    from aiosellers.ggsel.v2.inventory import InventoryProduct

    buyer = ChatBuyer(email="fixture-private@example.invalid")
    message = ChatMessage(
        id=1,
        text="fixture-private-text",
        author="buyer",
        is_read=False,
        created_at=None,
        attachments=[],
    )
    stock = InventoryProduct(id=1, value="fixture-private-license")
    assert "fixture-private" not in repr(buyer) + repr(message) + repr(stock)
    with pytest.raises(ValidationError) as err:
        InventoryProduct.model_validate(
            {"id": "fixture-private-input", "value": "fixture-private-license"}
        )
    assert "fixture-private" not in str(err.value)


def test_empty_or_mixed_archive_target_is_never_sent():
    async def test():
        from aiosellers.ggsel.v2.options import OptionsAPI

        transport, calls = mock_transport(httpx.Response(200, json={"success": True}))
        options = OptionsAPI(transport)
        for kwargs in (
            {},
            {"option_ids": []},
            {"option_ids": [1], "delete_all": "true"},
            {"option_ids": [-1]},
        ):
            with pytest.raises(ValueError):
                await options.archive(3, **kwargs)
        assert not calls

    run(test)
