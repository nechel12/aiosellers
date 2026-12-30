"""PlayerOK bot: log events; send chat replies only with --send-replies.

Never changes deal status. Complete a deal only after fulfilling it.

uv run python examples/playerok_bot.py
"""

import argparse
import asyncio

from aiosellers.playerok import Playerok
from aiosellers.playerok.events import (
    DealConfirmedEvent,
    ItemPaidEvent,
    ItemSentEvent,
    NewMessageEvent,
    PlayerokEvent,
)

client = Playerok()
send_replies = False


@client.on_message(text="!команды")
async def commands(event: NewMessageEvent) -> None:
    if send_replies:
        await event.client.chats.send_message(event.chat.id, text="!привет, !дата")
    else:
        print("Would send: !привет, !дата")


@client.on_message(text=lambda text: bool(text) and text.startswith("!"))
async def any_command(event: NewMessageEvent) -> None:
    if event.message.text == "!команды":
        return  # the specific handler above already handles this command
    if send_replies:
        await event.client.chats.send_message(event.chat.id, text=f"Команда: {event.message.text}")
    else:
        print("Would reply to command:", event.message.text)


@client.on_message(lambda event: event.message.user_id != event.client.me_id)
async def incoming(event: NewMessageEvent) -> None:
    print(event.chat.id, event.message.text)


@client.on_item_paid
async def paid(event: PlayerokEvent) -> None:
    if isinstance(event, ItemPaidEvent):
        print("Paid; fulfill before marking sent:", event.deal.id)


@client.on_item_sent
async def sent(event: PlayerokEvent) -> None:
    if isinstance(event, ItemSentEvent):
        print("sent", event.deal.id)


@client.on_deal_confirmed
async def confirmed(event: PlayerokEvent) -> None:
    if isinstance(event, DealConfirmedEvent):
        print("confirmed", event.deal.id)


async def main() -> None:
    await client.start_polling()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--send-replies", action="store_true", help="Send actual chat replies")
    send_replies = parser.parse_args().send_replies
    asyncio.run(main())
