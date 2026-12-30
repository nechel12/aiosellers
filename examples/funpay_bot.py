"""FunPay bot: log paid sales and chat events.

Use --send-replies to send real greetings and chat replies.

uv run python examples/funpay_bot.py
"""

import argparse
import asyncio

from aiosellers.funpay import FunPay
from aiosellers.funpay.events import NewMessageEvent, NewOrderEvent
from aiosellers.funpay.schemas import OrderSide, OrderStatuses

client = FunPay()
send_replies = False


@client.on_message(text="привет")
async def hi(event: NewMessageEvent) -> None:
    if event.message.author_id == event.client.account_id:
        return
    if send_replies:
        await event.message.answer("Ну привет...")
    else:
        print("Would greet chat:", event.chat.id)


@client.on_new_order()
async def paid(event: NewOrderEvent) -> None:
    if event.order.side is not OrderSide.SALE or event.order.status is not OrderStatuses.PAID:
        return
    if "аккаунт" not in (event.order.description or "").lower():
        return
    if not send_replies:
        print("Paid sale:", event.order.id)
        return
    chat = await event.client.chats.get_by_name(event.order.buyer_username, fetch=True)
    if chat is not None:
        await chat.send_text(f"Привет, {event.order.buyer_username}!")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--send-replies", action="store_true", help="Send actual chat replies")
    send_replies = parser.parse_args().send_replies
    asyncio.run(client.start_polling())
