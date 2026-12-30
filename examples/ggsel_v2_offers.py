"""Read-only GGsel V2 example; requires GGSEL_V2_API_KEY (or GGSEL_API_KEY)."""

import asyncio

from aiosellers import GGselV2


async def main() -> None:
    async with GGselV2() as client:
        page = await client.offers.list(page=1, limit=5)
        for offer in page.data:
            print(offer.id, offer.title_ru, offer.status)
        print("More pages:", page.pagination.has_next_page)


if __name__ == "__main__":
    asyncio.run(main())
