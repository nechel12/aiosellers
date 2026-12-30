"""Runnable examples must not make live writes without explicit opt-in."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from aiosellers.funpay.events import NewMessageEvent
from aiosellers.funpay.schemas import OrderSide, OrderStatuses
from aiosellers.playerok.events import ItemPaidEvent
from aiosellers.playerok.schemas import TransactionStatuses
from examples import (
    funpay_backtest,
    funpay_bot,
    funpay_reviews,
    ggsel_bot,
    playerok_bot,
    transactions,
)


def test_transaction_example_never_cancels():
    transaction = SimpleNamespace(
        operation="test", value=1, status=TransactionStatuses.PENDING, cancel=AsyncMock()
    )
    api = SimpleNamespace(
        list=AsyncMock(return_value=[transaction]),
        sbp_banks=AsyncMock(return_value=[]),
        cards=AsyncMock(return_value=[]),
    )
    with patch.object(transactions, "Playerok") as constructor:
        constructor.return_value.__aenter__.return_value = SimpleNamespace(transactions=api)
        asyncio.run(transactions.main())
    transaction.cancel.assert_not_awaited()


def test_playerok_paid_event_is_print_only():
    complete = AsyncMock()
    event = ItemPaidEvent(
        client=SimpleNamespace(deals=SimpleNamespace(complete=complete)),
        chat=None,
        deal=SimpleNamespace(id="deal"),
        message=None,
    )
    asyncio.run(playerok_bot.paid(event))
    complete.assert_not_awaited()


@pytest.mark.parametrize("status", list(OrderStatuses))
def test_funpay_order_only_greets_paid_sale(status):
    chat = SimpleNamespace(send_text=AsyncMock())
    lookup = AsyncMock(return_value=chat)
    event = SimpleNamespace(
        order=SimpleNamespace(
            id="o",
            status=status,
            side=OrderSide.SALE,
            buyer_username="buyer",
            description="аккаунт",
        ),
        client=SimpleNamespace(chats=SimpleNamespace(get_by_name=lookup)),
    )
    with patch.object(funpay_bot, "send_replies", False):
        asyncio.run(funpay_bot.paid(event))
    lookup.assert_not_awaited()
    with patch.object(funpay_bot, "send_replies", True):
        asyncio.run(funpay_bot.paid(event))
    assert chat.send_text.await_count == int(status is OrderStatuses.PAID)
    event.order.side = OrderSide.PURCHASE
    lookup.reset_mock()
    with patch.object(funpay_bot, "send_replies", True):
        asyncio.run(funpay_bot.paid(event))
    lookup.assert_not_awaited()


def test_chat_and_review_examples_do_not_write_by_default():
    message = SimpleNamespace(answer=AsyncMock(), author_id=12, text="привет")
    chat = SimpleNamespace(id=12, send_text=AsyncMock())
    reply_review = AsyncMock()
    send_message = AsyncMock()
    client = SimpleNamespace(
        account_id=1,
        chats=SimpleNamespace(send_message=send_message),
        orders=SimpleNamespace(reply_review=reply_review),
    )
    event = SimpleNamespace(client=client, message=message, chat=chat, order_id="order")
    for module, call in (
        (funpay_bot, funpay_bot.hi),
        (funpay_reviews, funpay_reviews.thanks),
        (ggsel_bot, ggsel_bot.hi),
        (playerok_bot, playerok_bot.commands),
        (playerok_bot, playerok_bot.any_command),
    ):
        with patch.object(module, "send_replies", False):
            asyncio.run(call(event))
    for mutation in (message.answer, chat.send_text, reply_review, send_message):
        mutation.assert_not_awaited()


def test_backtest_prints_replay_without_dispatching_handlers(capsys):
    async def replay(**_kwargs):
        yield NewMessageEvent(
            client=None,
            chat=SimpleNamespace(name="demo"),
            message=SimpleNamespace(id=1, text="synthetic"),
        )

    with patch.object(funpay_backtest, "FunPay") as constructor:
        client = constructor.return_value.__aenter__.return_value
        client.replay_messages = replay
        client.backtest_messages = AsyncMock()
        client._dispatch = AsyncMock()
        asyncio.run(funpay_backtest.main())
        client.backtest_messages.assert_not_awaited()
        client._dispatch.assert_not_awaited()
    assert "demo 1 synthetic" in capsys.readouterr().out


def test_all_chat_and_review_samples_default_to_no_replies():
    assert not any(
        module.send_replies for module in (funpay_bot, funpay_reviews, ggsel_bot, playerok_bot)
    )
