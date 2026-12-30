"""Offline conformance to the eleven published GGsel V2 chat operation pages."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime
from unittest.mock import AsyncMock
from uuid import UUID

import httpx
import pytest
from pydantic import ValidationError

from aiosellers.ggsel.v2.chats import (
    Chat,
    ChatCursor,
    ChatMessage,
    ChatsAPI,
    PrePurchaseChat,
    PrePurchaseChatsAPI,
    PrePurchaseMessage,
)
from aiosellers.ggsel.v2.config import GGselV2Config
from aiosellers.ggsel.v2.exceptions import V2UncertainWriteError
from aiosellers.ggsel.v2.transport import V2Transport

STAMP = "2026-01-01T01:02:03.123456Z"
NEXT = {"last_message_at_from": STAMP, "after_id": 11}
PAGINATION = {
    "limit": 50,
    "has_next_page": False,
    "unread_chats_count": 2,
    "next_filter": NEXT,
}
ATTACHMENT = {
    "id": 20,
    "type": "image",
    "url": "https://example.invalid/signed",
    "expires_at": "2026-01-01T03:04:05Z",
}
MSG = {
    "id": 12,
    "text": "fixture",
    "author": "seller",
    "is_read": None,
    "created_at": STAMP,
    "attachments": [ATTACHMENT],
}
LAST = {
    "id": 12,
    "text": "fixture",
    "author": "buyer",
    "has_image": False,
    "created_at": STAMP,
}
CHAT = {
    "id": 11,
    "order_id": 21,
    "offer": {"id": 31, "title": None},
    "buyer": {"email": None},
    "is_unread": True,
    "unread_count": 2,
    "last_message": LAST,
    "last_message_at": STAMP,
    "created_at": STAMP,
}
SYSTEM = {
    "id": 41,
    "kind": "notifications",
    "is_read_only": True,
    "is_unread": False,
    "unread_count": 0,
    "last_message": None,
    "last_message_at": None,
    "created_at": STAMP,
}
PRE_CHAT = {
    "id": 11,
    "offer": {"id": 31, "title": "Offer"},
    "buyer": {"username": None},
    "status": "active",
    "stop_reason": None,
    "is_unread": False,
    "last_message": LAST,
    "last_message_at": STAMP,
    "created_at": STAMP,
    "expires_at": "2026-01-02T00:00:00Z",
    "stopped_at": None,
}
PRE_MSG = {**MSG, "image_placeholder_key": None}
MSG_PAGE = {
    "limit": 50,
    "has_older_messages": True,
    "has_newer_messages": False,
}
INPUT_ID = UUID("12345678-1234-4567-8abc-123456789012")
IMAGE = (
    "data:image/png;base64,"
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


def test_list_chats_filters_and_cursor_microseconds():
    async def run():
        transport = AsyncMock()
        transport.request.side_effect = [
            {"data": [CHAT], "pagination": PAGINATION},
            {"data": [], "pagination": PAGINATION | {"next_filter": None}},
        ]
        api = ChatsAPI(transport)
        page = await api.list(
            limit=100,
            last_message_at_from=STAMP,
            after_id=10,
            is_unread=False,
            offer_ids="31,32",
            order_ids="21",
            buyer_email="fixture@example.invalid",
            locale="en",
        )
        transport.request.assert_awaited_once_with(
            "GET",
            "chats",
            params={
                "limit": 100,
                "filter[last_message_at_from]": STAMP,
                "filter[after_id]": 10,
                "filter[is_unread]": False,
                "filter[offer_ids]": "31,32",
                "filter[order_ids]": "21",
                "filter[buyer_email]": "fixture@example.invalid",
            },
            headers={"locale": "en"},
        )
        assert isinstance(page.data[0], Chat)
        assert page.data[0].last_message_at == STAMP
        assert page.data[0].offer.title is None
        cursor = page.pagination.next_filter
        assert cursor == ChatCursor(**NEXT)
        empty = await api.list(**cursor.model_dump(), is_unread=True)
        assert empty.data == []
        assert empty.pagination.resume_cursor(cursor) == cursor

    asyncio.run(run())


def test_system_list_and_message_history():
    async def run():
        transport = AsyncMock()
        transport.request.side_effect = [
            {"data": [SYSTEM]},
            {"data": [MSG], "pagination": MSG_PAGE},
            {"data": [MSG], "pagination": MSG_PAGE},
        ]
        api = ChatsAPI(transport)
        system = await api.list_system(locale="ru")
        transport.request.assert_awaited_once_with("GET", "chats/system", headers={"locale": "ru"})
        assert system[0].kind == "notifications"
        assert system[0].is_read_only is True
        older = await api.list_messages(11, before_id=12, limit=1)
        transport.request.assert_awaited_with(
            "GET", "chats/11/messages", params={"limit": 1, "before_id": 12}
        )
        assert isinstance(older.data[0], ChatMessage)
        assert older.pagination.has_older_messages
        assert older.data[0].is_read is None
        assert older.data[0].attachments[0].expires_at == datetime.fromisoformat(
            ATTACHMENT["expires_at"]
        )
        await api.list_messages(41, after_id=10)
        transport.request.assert_awaited_with("GET", "chats/41/messages", params={"after_id": 10})

    asyncio.run(run())


def test_buyer_message_send_and_read_payloads():
    async def run():
        transport = AsyncMock()
        transport.request.side_effect = [
            {"data": MSG},
            {"data": MSG},
            {"data": {"success": True, "unread_count": 0}},
            {"data": {"success": True, "unread_count": 1}},
            {"data": {"success": True, "unread_count": 0}},
        ]
        api = ChatsAPI(transport)
        sent = await api.send_message(
            11, text="x", image=IMAGE, idempotency_key="stable", locale="en"
        )
        assert sent.id == 12
        transport.request.assert_awaited_once_with(
            "POST",
            "chats/11/messages",
            json_body={"text": "x", "image": IMAGE},
            headers={"Idempotency-Key": "stable", "locale": "en"},
            expected=201,
        )
        await api.send_message(11, image=IMAGE)
        transport.request.assert_awaited_with(
            "POST", "chats/11/messages", json_body={"image": IMAGE}, headers=None, expected=201
        )
        assert (await api.mark_as_read(11)).unread_count == 0
        transport.request.assert_awaited_with("POST", "chats/11/read", json_body=None)
        assert (await api.mark_as_read(11, last_message_id=12)).unread_count == 1
        transport.request.assert_awaited_with(
            "POST", "chats/11/read", json_body={"last_message_id": 12}
        )
        await api.mark_as_read(11, last_message_id=None)
        transport.request.assert_awaited_with(
            "POST", "chats/11/read", json_body={"last_message_id": None}
        )

    asyncio.run(run())


def test_pre_purchase_all_six_operations():
    async def run():
        transport = AsyncMock()
        transport.request.side_effect = [
            {"data": [PRE_CHAT], "pagination": PAGINATION},
            {"data": PRE_CHAT},
            {"data": [PRE_MSG], "pagination": MSG_PAGE},
            {"data": PRE_MSG},
            {"data": {"success": True, "is_unread": False}},
            {"data": {"success": True, "status": "stopped_by_seller"}},
        ]
        api = PrePurchaseChatsAPI(transport)
        page = await api.list(
            limit=50,
            last_message_at_from=STAMP,
            after_id=11,
            is_unread=False,
            offer_ids="31",
            buyer_email="fixture@example.invalid",
            q="Offer",
        )
        assert isinstance(page.data[0], PrePurchaseChat)
        transport.request.assert_awaited_once_with(
            "GET",
            "anonymous_chats",
            params={
                "limit": 50,
                "filter[last_message_at_from]": STAMP,
                "filter[after_id]": 11,
                "filter[is_unread]": False,
                "filter[offer_ids]": "31",
                "filter[buyer_email]": "fixture@example.invalid",
                "filter[q]": "Offer",
            },
        )
        assert (await api.get(11)).status == "active"
        transport.request.assert_awaited_with("GET", "anonymous_chats/11")
        history = await api.list_messages(11, after_id=12, limit=100)
        assert isinstance(history.data[0], PrePurchaseMessage)
        assert history.data[0].image_placeholder_key is None
        transport.request.assert_awaited_with(
            "GET", "anonymous_chats/11/messages", params={"limit": 100, "after_id": 12}
        )
        assert (await api.send_message(11, input_id=INPUT_ID, text="x")).id == 12
        transport.request.assert_awaited_with(
            "POST",
            "anonymous_chats/11/messages",
            json_body={"text": "x", "input_id": str(INPUT_ID)},
            expected=(200, 201),
        )
        assert (await api.mark_as_read(11, last_message_id=12)).is_unread is False
        transport.request.assert_awaited_with(
            "POST", "anonymous_chats/11/read", json_body={"last_message_id": 12}
        )
        assert (await api.stop(11)).status == "stopped_by_seller"
        transport.request.assert_awaited_with("POST", "anonymous_chats/11/stop")

    asyncio.run(run())


@pytest.mark.parametrize("bad_id", [False, True, 0, -1, 1.0, "11", "../11"])
def test_all_chat_path_operations_reject_bad_ids_before_request(bad_id):
    async def run():
        transport = AsyncMock()
        buyer, pre = ChatsAPI(transport), PrePurchaseChatsAPI(transport)
        for call, kwargs in (
            (buyer.list_messages, {}),
            (buyer.send_message, {"text": "x"}),
            (buyer.mark_as_read, {}),
            (pre.get, {}),
            (pre.list_messages, {}),
            (pre.send_message, {"text": "x", "input_id": INPUT_ID}),
            (pre.mark_as_read, {"last_message_id": 12}),
            (pre.stop, {}),
        ):
            with pytest.raises(ValueError):
                await call(bad_id, **kwargs)
        transport.request.assert_not_awaited()

    asyncio.run(run())


@pytest.mark.parametrize(
    "kwargs",
    [
        {"limit": 0},
        {"limit": 101},
        {"limit": True},
        {"before_id": 0},
        {"after_id": False},
        {"before_id": 12, "after_id": 13},
    ],
)
def test_history_invalid_parameters(kwargs):
    async def run():
        transport = AsyncMock()
        for api in (ChatsAPI(transport), PrePurchaseChatsAPI(transport)):
            with pytest.raises(ValueError):
                await api.list_messages(11, **kwargs)
        transport.request.assert_not_awaited()

    asyncio.run(run())


@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        {"text": "  "},
        {"text": 1},
        {"text": "x" * 4001},
        {"image": "not-uri"},
        {"image": "data:image/png;base64,="},
        {"image": "data:image/png;base64,"},
        {"image": "data:image/gif;base64,YQ=="},
        {"text": "x", "idempotency_key": ""},
        {"text": "x", "idempotency_key": "é"},
        {"text": "x", "idempotency_key": "a" * 65},
        {"text": "x", "locale": "en\r\nX:"},
    ],
)
def test_buyer_send_invalid_payload(kwargs):
    async def run():
        transport = AsyncMock()
        with pytest.raises(ValueError):
            await ChatsAPI(transport).send_message(11, **kwargs)
        transport.request.assert_not_awaited()

    asyncio.run(run())


@pytest.mark.parametrize("input_id", ["not-uuid", "12345678-1234-1567-8abc-123456789012", 1])
def test_pre_purchase_requires_uuidv4(input_id):
    async def run():
        transport = AsyncMock()
        with pytest.raises(ValueError):
            await PrePurchaseChatsAPI(transport).send_message(11, input_id=input_id, text="x")
        transport.request.assert_not_awaited()

    asyncio.run(run())


def test_cursor_and_write_response_validation():
    async def run():
        transport = AsyncMock()
        buyer, pre = ChatsAPI(transport), PrePurchaseChatsAPI(transport)
        for bad in (
            {"after_id": 11},
            {"last_message_at_from": "2026-01-01"},
            {"is_unread": 1},
            {"last_message_at_from": STAMP, "after_id": False},
        ):
            with pytest.raises(ValueError):
                await buyer.list(**bad)
        with pytest.raises(ValueError):
            await buyer.mark_as_read(11, last_message_id=False)
        with pytest.raises(ValueError):
            await pre.mark_as_read(11, last_message_id=None)
        transport.request.assert_not_awaited()
        transport.request.side_effect = [
            {"data": [], "pagination": PAGINATION | {"has_next_page": True, "next_filter": None}},
            {"data": {"id": 12}},
            {"data": {}},
            {"data": {"success": True}},
            {"data": {"success": True}},
        ]
        with pytest.raises(ValidationError):
            await buyer.list()
        with pytest.raises(ValidationError):
            await buyer.send_message(11, text="x")
        with pytest.raises(ValidationError):
            await pre.send_message(11, input_id=INPUT_ID, text="x")
        with pytest.raises(ValidationError):
            await buyer.mark_as_read(11)
        with pytest.raises(ValidationError):
            await pre.stop(11)

    asyncio.run(run())


def test_datetime_cursor_and_extra_boundary_inputs():
    async def run():
        transport = AsyncMock()
        transport.request.return_value = {"data": [], "pagination": PAGINATION}
        buyer = ChatsAPI(transport)
        dt = datetime.fromisoformat(STAMP)
        await buyer.list(last_message_at_from=dt)
        transport.request.assert_awaited_once_with(
            "GET",
            "chats",
            params={"filter[last_message_at_from]": dt.isoformat()},
            headers=None,
        )
        transport.request.reset_mock()
        for bad in ({"last_message_at_from": "bad date time"}, {"offer_ids": [31]}):
            with pytest.raises(ValueError):
                await buyer.list(**bad)
        # One payload exceeds the encoded bound; the other decodes to one
        # extra byte at the same encoded length as an exactly-5-MiB payload.
        for image in (
            12,
            "data:image/png;base64," + ("A" * (((5 * 1024 * 1024 + 2) // 3) * 4 + 4)),
            "data:image/png;base64," + ("A" * (((5 * 1024 * 1024 + 2) // 3) * 4)),
        ):
            with pytest.raises(ValueError):
                await buyer.send_message(11, image=image)
        transport.request.assert_not_awaited()

    asyncio.run(run())


def test_real_transport_pre_purchase_replay_status_and_no_automatic_write_retry():
    async def run():
        requests = []
        outcomes = [
            httpx.Response(201, json={"data": PRE_MSG}),
            httpx.Response(200, json={"data": PRE_MSG}, headers={"Idempotent-Replayed": "true"}),
            httpx.ReadTimeout("fixture timeout"),
        ]

        def respond(request):
            requests.append(request)
            outcome = outcomes.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        transport = V2Transport(
            GGselV2Config(api_key="fixture-key"),
            transport=httpx.MockTransport(respond),
        )
        try:
            api = PrePurchaseChatsAPI(transport)
            for _ in range(2):
                reply = await api.send_message(11, input_id=INPUT_ID, image=IMAGE)
                assert reply.id == 12
            with pytest.raises(V2UncertainWriteError):
                await ChatsAPI(transport).send_message(11, text="x", idempotency_key="key")
            assert len(requests) == 3
            assert requests[0].url.path == "/api_sellers/v2/anonymous_chats/11/messages"
            assert json.loads(requests[0].content) == {"input_id": str(INPUT_ID), "image": IMAGE}
            assert requests[0].content == requests[1].content
            assert requests[2].headers["Idempotency-Key"] == "key"
        finally:
            await transport.close()

    asyncio.run(run())
