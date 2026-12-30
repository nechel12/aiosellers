"""Offline regression tests for PlayerOK recovery, writes and lifecycle."""

import asyncio
from contextlib import aclosing
from datetime import datetime, timezone
from io import BytesIO
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, mock

from aiosellers.playerok import Playerok
from aiosellers.playerok.core.exceptions import (
    DealStatusNotConfirmedError,
    MessageNotDeliveredError,
    PaginationError,
    PartialMessageDeliveryError,
)
from aiosellers.playerok.events import NewMessageEvent
from aiosellers.playerok.listener import EventListener
from aiosellers.playerok.raw.chats import RawChatService
from aiosellers.playerok.raw.items import RawItemsService
from aiosellers.playerok.schemas import Chat, ChatMessage, ItemDeal, PageInfo
from tests.test_playerok_listener import _WS, _Client, _RawChats, _Socket


def started_client(raw):
    client = Playerok("synthetic")
    client._transport = SimpleNamespace(close=mock.AsyncMock())
    client._raw = raw
    client._me_id = "me"
    return client


def deal(status):
    return ItemDeal(id="deal", status=status, direction="OUT")


def message():
    return ChatMessage(
        id="missed", text="recover", created_at=datetime.now(timezone.utc), is_read=False
    )


class RecoveryTests(IsolatedAsyncioTestCase):
    async def test_resync_retries_failed_fetch_on_same_socket(self):
        missed = message()
        chat = Chat(id="chat", type="PM", last_message=missed)
        raw = _RawChats(messages=SimpleNamespace(messages=[missed]))
        raw.get_chats = mock.AsyncMock(
            side_effect=[RuntimeError("transient"), SimpleNamespace(chats=[chat])]
        )
        listener = EventListener(_Client(chats=raw))
        listener._needs_resync = True
        socket = _Socket(listener, [{"type": "connection_ack"}])
        with (
            mock.patch("websockets.connect", return_value=socket) as connect,
            mock.patch("aiosellers.playerok.listener._RESYNC_RETRY_DELAY", 0.01),
        ):
            async with aclosing(listener._socket_events()) as stream:
                while True:
                    event = await asyncio.wait_for(anext(stream), 1)
                    if isinstance(event, NewMessageEvent):
                        break
        self.assertEqual(event.message.id, "missed")
        self.assertFalse(listener._needs_resync)
        self.assertEqual(raw.get_chats.await_count, 2)
        connect.assert_called_once()

    async def test_eviction_sends_complete_and_caps_schemas(self):
        listener = EventListener(_Client(), state_limit=1)
        listener._ws = _WS()
        for i in range(3):
            chat = Chat(id=f"chat-{i}", type="PM")
            listener.remember_chat(chat)
            await listener._send(listener._chat_message_frame(chat.id))
        self.assertEqual(list(listener._chats), ["chat-2"])
        self.assertEqual(listener.known_chat_ids, {"chat-2"})
        self.assertEqual(set(listener.chat_subscriptions.values()), {"chat-2"})
        frames = listener._ws.frames
        self.assertEqual(
            [frame["type"] for frame in frames],
            ["subscribe", "complete", "subscribe", "complete", "subscribe"],
        )
        self.assertEqual(frames[0]["id"], frames[1]["id"])
        self.assertEqual(frames[2]["id"], frames[3]["id"])


class WriteAndPaginationTests(IsolatedAsyncioTestCase):
    async def test_complete_rejects_unconfirmed_transition(self):
        raw = SimpleNamespace(
            deals=SimpleNamespace(
                update_deal=mock.AsyncMock(return_value=None),
                get_deal=mock.AsyncMock(return_value=deal("PAID")),
            )
        )
        client = started_client(raw)
        with self.assertRaises(DealStatusNotConfirmedError):
            await client.deals.complete("deal")
        raw.deals.get_deal.return_value = deal("SENT")
        self.assertEqual((await client.deals.complete("deal")).status, "SENT")
        raw.deals.update_deal.return_value = deal("PAID")
        with self.assertRaises(DealStatusNotConfirmedError):
            await client.deals.complete("deal")

    async def test_missing_and_cycling_cursors_fail_without_unbounded_requests(self):
        page = SimpleNamespace(
            items=[SimpleNamespace(id="item")],
            page_info=PageInfo(has_next_page=True, end_cursor=None),
        )
        raw = SimpleNamespace(items=SimpleNamespace(get_items=mock.AsyncMock(return_value=page)))
        client = started_client(raw)
        with self.assertRaises(PaginationError):
            await client.items.list(limit=3, category_id="category")
        self.assertEqual(raw.items.get_items.await_count, 1)
        raw.items.get_items.reset_mock()
        raw.items.get_items.side_effect = [
            SimpleNamespace(items=page.items, page_info=PageInfo(has_next_page=True, end_cursor=c))
            for c in ("a", "b", "a")
        ]
        with self.assertRaises(PaginationError):
            async for _ in client.items.iter(category_id="category"):
                pass
        self.assertEqual(raw.items.get_items.await_count, 3)

    async def test_remove_and_missing_refresh_invalidate_cached_item(self):
        raw = SimpleNamespace(
            items=SimpleNamespace(
                get_item=mock.AsyncMock(
                    side_effect=[
                        SimpleNamespace(id="item"),
                        None,
                        SimpleNamespace(id="item"),
                        None,
                        None,
                    ]
                ),
                remove_item=mock.AsyncMock(return_value=True),
            )
        )
        client = started_client(raw)
        self.assertIsNotNone(await client.items.get("item"))
        self.assertTrue(await client.items.remove("item"))
        self.assertIsNone(await client.items.get("item"))
        self.assertIsNotNone(await client.items.get("item"))
        self.assertIsNone(await client.items.get("item", force_refresh=True))
        self.assertIsNone(await client.items.get("item"))

    async def test_update_attachment_cancellation_closes_owned_handle(self):
        owned_file = BytesIO(b"data")
        transport = SimpleNamespace(config=SimpleNamespace(proxy=None), request=mock.AsyncMock())
        raw = RawItemsService(transport)
        with mock.patch(
            "aiosellers.playerok.raw.items.prepare_image_file",
            mock.AsyncMock(side_effect=[(owned_file, True), asyncio.CancelledError()]),
        ):
            with self.assertRaises(asyncio.CancelledError):
                await raw.update_item("item", add_attachments=[b"a", b"b"])
        self.assertTrue(owned_file.closed)
        transport.request.assert_not_awaited()

    async def test_photo_and_text_partial_outcomes_are_explicit(self):
        def response(msg):
            return SimpleNamespace(json=lambda: {"data": {"createChatMessage": msg}})

        transport = SimpleNamespace(config=SimpleNamespace(proxy=None), request=mock.AsyncMock())
        raw = RawChatService(transport)
        good = message().model_dump(by_alias=True)
        with mock.patch(
            "aiosellers.playerok.raw.chats.prepare_image_file",
            mock.AsyncMock(return_value=(BytesIO(b"data"), False)),
        ):
            transport.request.side_effect = [response(None)]
            with self.assertRaises(MessageNotDeliveredError):
                await raw.send_message("chat", photo=b"data", text="text")
            self.assertEqual(transport.request.await_count, 1)
            transport.request.reset_mock()
            transport.request.side_effect = [response(good), response(None)]
            with self.assertRaises(PartialMessageDeliveryError) as err:
                await raw.send_message("chat", photo=b"data", text="text")
            self.assertEqual(err.exception.photo_message_id, "missed")
            self.assertEqual(transport.request.await_count, 2)


class ListenerLifecycleTests(IsolatedAsyncioTestCase):
    async def test_concurrent_active_stream_rejected_and_slot_reusable(self):
        raw_chats = SimpleNamespace(
            get_chats=mock.AsyncMock(
                return_value=SimpleNamespace(chats=[Chat(id="chat", type="PM")])
            )
        )
        client = started_client(SimpleNamespace(chats=raw_chats))

        async def idle(self):
            await asyncio.Future()
            if False:
                yield

        with mock.patch.object(EventListener, "_socket_events", idle):
            async with aclosing(client.listen(reviews=False)) as first:
                await anext(first)
                listener = client._listener
                async with aclosing(client.listen(reviews=False)) as second:
                    with self.assertRaisesRegex(RuntimeError, "active event listener"):
                        await anext(second)
                self.assertIs(client._listener, listener)
            self.assertIsNone(client._listener)
            async with aclosing(client.listen(reviews=False)) as new:
                await anext(new)
                await client.close()
                with self.assertRaises(StopAsyncIteration):
                    await anext(new)
        self.assertIsNone(client._listener)
