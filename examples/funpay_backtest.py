"""Read existing FunPay chat history from the API and print events only.

Requires credentials and network access. No registered bot handlers are run.

uv run python examples/funpay_backtest.py
"""

import asyncio

from aiosellers.funpay import FunPay
from aiosellers.funpay.events import NewMessageEvent, NewReviewEvent


async def main() -> None:
    async with FunPay() as client:
        async for event in client.replay_messages(limit=20):
            if isinstance(event, NewMessageEvent):
                print("message", event.chat.name, event.message.id, event.message.text)
            elif isinstance(event, NewReviewEvent):
                print("review", event.order_id, event.message.text)


if __name__ == "__main__":
    asyncio.run(main())
