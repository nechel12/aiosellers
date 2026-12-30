"""Offline regression tests for FunPay audit findings."""

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiosellers.core.state import MemoryStateStore
from aiosellers.funpay import FunPay, FunPayClientConfig
from aiosellers.funpay.core.config import FunPayConfig
from aiosellers.funpay.entities.chat import Chat, Message
from aiosellers.funpay.events import NewMessageEvent
from aiosellers.funpay.exceptions import (
    FeedbackEditingError,
    MessageDeliveryUncertainError,
    RateLimitedError,
    RequestFailedError,
)
from aiosellers.funpay.listener import EventListener
from aiosellers.funpay.parsers.chats import parse_history
from aiosellers.funpay.parsers.orders import parse_order_list
from aiosellers.funpay.raw.chats import RawChats
from aiosellers.funpay.raw.orders import RawOrders
from aiosellers.funpay.schemas import EventTypes, OrderSide
from aiosellers.funpay.schemas.enums import Currency
from aiosellers.funpay.schemas.models import TransactionSnapshot


def _response(body):
    return SimpleNamespace(status_code=200, json=lambda: body)


def _item(message_id, author, text):
    return {"id": message_id, "author": author, "html": f'<div class="chat-msg-text">{text}</div>'}


def _sent(items):
    return {
        "response": {"error": None},
        "objects": [{"type": "chat_node", "data": {"node": {"id": 3}, "messages": items}}],
    }


def _snap(message_id, author, text):
    return parse_history(
        [_item(message_id, author, text)],
        3,
        self_id=5,
        self_username="seller",
        interlocutor_id=9,
        interlocutor_name="buyer",
    )[0]


class _Transport:
    account_id = 5
    username = "seller"
    rate_limited_until = 0

    def __init__(self, body):
        self.body = body
        self.posts = 0

    async def refresh_profile(self):
        pass

    async def request(self, method, path, **kwargs):
        assert method == "POST"
        self.posts += 1
        if isinstance(self.body, Exception):
            raise self.body
        return _response(self.body)


class _RawChats(RawChats):
    async def _node_message_id(self, chat_id):
        return 10 if self.transport.posts == 0 else 13


class AuditSendTests(unittest.IsolatedAsyncioTestCase):
    async def test_send_confirmation_rate_limit_retries_read_only(self):
        transport = _Transport(_sent([]))
        raw = _RawChats(transport)
        raw.history = AsyncMock(side_effect=[RateLimitedError("slow"), [_snap(11, 5, "sent")]])
        with patch("aiosellers.funpay.raw.base.asyncio.sleep", AsyncMock()):
            message = await raw.send(3, "sent", None, False)
        self.assertEqual(message.id, 11)
        self.assertEqual(transport.posts, 1)
        self.assertEqual(raw.history.await_count, 2)

    async def test_write_timeout_is_uncertain_not_retried(self):
        transport = _Transport(TimeoutError())
        raw = _RawChats(transport)
        with self.assertRaises(MessageDeliveryUncertainError):
            await raw.send(3, "sent", None, False)
        self.assertEqual(transport.posts, 1)

    async def test_selects_own_new_matching_text_not_latest_incoming(self):
        transport = _Transport(
            _sent([_item(11, 5, "sent"), _item(12, 9, "sent"), _item(13, 5, "different")])
        )
        raw = _RawChats(transport)
        result = await raw.send(3, "sent", None, False)
        self.assertEqual((result.id, result.author_id), (11, 5))
        self.assertEqual(transport.posts, 1)

    async def test_old_own_or_unrelated_new_message_is_not_confirmation(self):
        transport = _Transport(_sent([_item(10, 5, "sent"), _item(12, 9, "sent")]))
        raw = _RawChats(transport)
        raw.history = AsyncMock(return_value=[_snap(13, 5, "different")])
        with self.assertRaises(MessageDeliveryUncertainError):
            await raw.send(3, "sent", None, False)
        self.assertEqual(transport.posts, 1)

    async def test_multiple_matching_own_messages_are_ambiguous(self):
        transport = _Transport(_sent([_item(11, 5, "sent"), _item(12, 5, "sent")]))
        raw = _RawChats(transport)
        raw.history = AsyncMock(return_value=[_snap(12, 5, "sent")])
        with self.assertRaises(MessageDeliveryUncertainError):
            await raw.send(3, "sent", None, False)
        raw.history.assert_not_awaited()
        self.assertEqual(transport.posts, 1)

    async def test_repeated_confirmation_failure_never_resends(self):
        transport = _Transport(_sent([]))
        raw = _RawChats(transport)
        raw.history = AsyncMock(side_effect=RateLimitedError("slow"))
        with patch("aiosellers.funpay.raw.base.asyncio.sleep", AsyncMock()):
            with self.assertRaises(MessageDeliveryUncertainError):
                await raw.send(3, "sent", None, False)
        self.assertEqual(raw.history.await_count, 3)
        self.assertEqual(transport.posts, 1)

    async def test_image_confirmation_requires_matching_file_id(self):
        def image(message_id, file_id):
            return {
                "id": message_id,
                "author": 5,
                "html": (
                    f'<a class="chat-img-link" href="image" data-image-id="{file_id}"><img></a>'
                ),
            }

        transport = _Transport(_sent([image(11, 42), image(12, 43)]))
        result = await _RawChats(transport).send(3, None, 42, False)
        self.assertEqual(result.id, 11)
        transport = _Transport(_sent([image(11, 43), image(12, 44)]))
        raw = _RawChats(transport)
        raw.history = AsyncMock(return_value=[])
        with self.assertRaises(MessageDeliveryUncertainError):
            await raw.send(3, None, 42, False)
        self.assertEqual(transport.posts, 1)

    async def test_review_and_delete_check_http_200_application_error(self):
        raw = RawOrders(_Transport({"error": True, "msg": "denied"}))
        with self.assertRaisesRegex(FeedbackEditingError, "denied"):
            await raw.review("ABCD1234", "thanks", 5)
        with self.assertRaisesRegex(FeedbackEditingError, "denied"):
            await raw.delete_review("ABCD1234")


def _bookmark(chat_id, node):
    return f'<a class="contact-item" data-id="{chat_id}" data-node-msg="{node}"><div class="contact-item-message">msg</div></a>'


def _runner(tag, html):
    return {"objects": [{"type": "chat_bookmarks", "tag": tag, "data": html}]}


def _order(order_id, status="paid"):
    return f'<a class="tc-item info"><div class="tc-order">#{order_id}</div><div class="tc-status">{status}</div></a>'


class AuditListenerTests(unittest.IsolatedAsyncioTestCase):
    def listener(self, **kwargs):
        client = FunPay("test-key")
        client._account_id = 5
        client._transport = _Transport({})
        raw = SimpleNamespace(account=SimpleNamespace(), chats=SimpleNamespace())
        client._raw = raw
        return client, EventListener(client, **kwargs), raw

    async def test_history_retried_without_same_bookmark_in_delta(self):
        _, listener, raw = self.listener()
        raw.account.runner_poll = AsyncMock(
            side_effect=[
                _runner("a", _bookmark(3, 10)),
                _runner("b", _bookmark(3, 11)),
                {"objects": []},
            ]
        )
        raw.chats.history = AsyncMock(side_effect=[OSError("temporary"), [_snap(11, 9, "new")]])
        await listener.tick(orders=False, purchases=False)
        events = await listener.tick(orders=False, purchases=False)
        self.assertEqual(events, [])
        self.assertEqual(listener._chats[3][0], 10)
        retry = await listener.tick(orders=False, purchases=False)
        self.assertEqual([e.message.id for e in retry if e.type is EventTypes.NEW_MESSAGE], [11])
        self.assertEqual(listener._chats[3][0], 11)
        self.assertEqual(raw.chats.history.await_count, 2)

    async def test_over_limit_full_bookmarks_do_not_replay_old_chats(self):
        _, listener, raw = self.listener(chat_state_limit=2)
        html = "".join(_bookmark(i, 100 + i) for i in range(1, 4))
        raw.account.runner_poll = AsyncMock(return_value=_runner("a", html))
        raw.chats.history = AsyncMock(return_value=[])
        first = await listener.tick(orders=False, purchases=False)
        self.assertEqual(len(first), 2)
        self.assertEqual(set(listener._chats), {2, 3})
        self.assertEqual(await listener.tick(orders=False, purchases=False), [])
        raw.chats.history.assert_not_awaited()

    async def test_history_attempts_are_bounded(self):
        _, listener, raw = self.listener(chat_state_limit=2)
        raw.chats.history = AsyncMock(return_value=[])
        for chat_id in range(5):
            await listener._history_since(raw, chat_id, 10, 1)
        self.assertEqual(len(listener._chat_history_attempts), 2)

    async def test_sent_aliases_share_capacity_and_live_sends_survive_restore(self):
        store = MemoryStateStore()
        await store.set("funpay:5:listener", {"version": 1, "sent": [[3, 10]]})
        _, listener, _ = self.listener(state=store, chat_state_limit=2)
        listener.remember_sent("4", 11)
        await listener._ensure_state_loaded(5)
        self.assertTrue(listener.was_sent(3, 10))
        self.assertTrue(listener.was_sent("4", 11))
        self.assertEqual(set(listener.sent_ids), {3, 4})

    async def test_malformed_counter_state_is_reset(self):
        store = MemoryStateStore()
        await store.set("funpay:5:listener", {"version": 1, "last_counts": []})
        _, listener, _ = self.listener(state=store)
        self.assertTrue(await listener._ensure_state_loaded(5))
        self.assertIsNone(listener._last_counts)
        self.assertFalse(listener._orders_ready)

    async def test_repeated_order_listener_cursor_is_incomplete(self):
        _, listener, raw = self.listener()
        raw.orders = SimpleNamespace(sales=AsyncMock(return_value=("again", [])))
        rows, complete = await listener._sales_rows(raw)
        self.assertEqual(rows, [])
        self.assertFalse(complete)
        self.assertEqual(raw.orders.sales.await_count, 2)

    async def test_opt_in_handler_errors_are_propagated(self):
        client = FunPay(FunPayClientConfig(golden_key="test-key", raise_handler_errors=True))
        callback = AsyncMock()

        @client.on_message()
        async def handler(event):
            raise RuntimeError("delivery failed")

        @client.on_message()
        async def successful(event):
            await callback(event)

        event = NewMessageEvent(client=client, chat=Chat(3), message=Message(11, "new", 3))
        with self.assertRaises(ExceptionGroup):
            await client._dispatch(event)
        callback.assert_awaited_once_with(event)


class AuditParserPaginationTests(unittest.IsolatedAsyncioTestCase):
    def test_bad_order_rows_and_statuses_rejected(self):
        header = '<h1 class="page-header">My sales</h1>'
        for html in (
            header + '<a class="tc-item"><div class="tc-status">Cancelled</div></a>',
            header + _order("ABCD1234", "unexpected state"),
        ):
            with self.assertRaises(RequestFailedError):
                parse_order_list(html, side=OrderSide.SALE)

    def test_internal_config_repr_does_not_show_credentials(self):
        config = FunPayConfig.from_client(
            FunPayClientConfig(golden_key="sentinel-key", proxy="http://sentinel-proxy")
        )
        self.assertNotIn("sentinel-key", repr(config))
        self.assertNotIn("sentinel-proxy", repr(config))

    async def test_order_pages_no_longer_drop_hidden_rows(self):
        client = FunPay("test-key")
        _, rows = parse_order_list(_order("ABCD1234") + _order("ABCD1235"), side=OrderSide.SALE)
        sales = AsyncMock(return_value=("next", rows))
        client._raw = SimpleNamespace(orders=SimpleNamespace(sales=sales))
        cursor, first = await client.orders.list(limit=1)
        self.assertEqual(cursor, "next")
        self.assertEqual([r.id for r in first], ["ABCD1234", "ABCD1235"])
        exact = [r async for r in client.orders.iter(limit=1)]
        self.assertEqual([r.id for r in exact], ["ABCD1234"])
        calls = sales.await_count
        self.assertEqual(await client.orders.list(limit=0), (None, []))
        self.assertEqual(sales.await_count, calls)
        with self.assertRaises(RequestFailedError):
            _ = [r async for r in client.orders.iter()]

    async def test_finance_pages_empty_continuation_and_repeated_cursor(self):
        client = FunPay("test-key")
        client._account_id = 5
        rows = [
            TransactionSnapshot(
                id=str(i),
                type="order",
                amount=1,
                currency=Currency.RUB,
                date="",
                description="",
                status="completed",
            )
            for i in range(2)
        ]
        tx = AsyncMock(side_effect=[("next", rows), ("other", []), (None, rows)])
        client._raw = SimpleNamespace(finance=SimpleNamespace(transactions=tx))
        cursor, page = await client.finance.transactions(limit=1)
        self.assertEqual((cursor, len(page)), ("next", 2))
        self.assertEqual(await client.finance.transactions(limit=0), (None, []))
        exact = [r async for r in client.finance.iter_transactions(limit=1)]
        self.assertEqual(len(exact), 1)
        self.assertEqual(tx.await_count, 3)
        tx.side_effect = None
        tx.return_value = ("next", rows)
        with self.assertRaises(RequestFailedError):
            _ = [r async for r in client.finance.iter_transactions(limit=0)]
