"""GGsel bot: log chat events and sales; send replies only with --send-replies.

uv run python examples/ggsel_bot.py
"""

import argparse
import asyncio

from aiosellers.ggsel import GGsel
from aiosellers.ggsel.events import NewMessageEvent, NewSaleEvent

client = GGsel()
send_replies = False


@client.on_message(text="привет")
async def hi(event: NewMessageEvent) -> None:
    if send_replies:
        await event.chat.send_text("Ну привет...")
    else:
        print("Would greet chat:", event.chat.id)


@client.on_new_sale()
async def sold(event: NewSaleEvent) -> None:
    print(f"New sale #{event.sale.invoice_id}: {event.sale.product_name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--send-replies", action="store_true", help="Send actual chat replies")
    send_replies = parser.parse_args().send_replies
    asyncio.run(client.start_polling())
