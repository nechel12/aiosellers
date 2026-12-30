"""Log new FunPay reviews; send real replies only with --send-replies.

For production, implement durable application-level idempotency.

uv run python examples/funpay_reviews.py
"""

import argparse
import asyncio

from aiosellers.funpay import FunPay
from aiosellers.funpay.events import NewReviewEvent

client = FunPay()
send_replies = False


@client.on_new_review()
async def thanks(event: NewReviewEvent) -> None:
    if not event.order_id:
        return
    if send_replies:
        await event.client.orders.reply_review(event.order_id, "Спасибо за отзыв!")
    else:
        print("Would reply to review for order:", event.order_id)


async def main() -> None:
    await client.start_polling()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--send-replies", action="store_true", help="Send actual review replies")
    send_replies = parser.parse_args().send_replies
    asyncio.run(main())
