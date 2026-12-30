"""Public standalone client for GGsel Seller API V2."""

from __future__ import annotations

from typing import Self

from .advertising import AdvertisingAPI
from .categories import CategoriesAPI
from .chats import ChatsAPI, PrePurchaseChatsAPI
from .config import GGselV2Config
from .inventory import InventoryAPI
from .jobs import JobsAPI
from .offers import OffersAPI
from .options import OptionsAPI
from .transport import V2Transport


class GGselV2:
    """API-key-only client, separate from the V1 seller session.

    No seller ID, ApiLogin, or network handshake is required to start it.
    Requests also open the transport lazily. Prefer an async context manager
    (or explicitly close the client) to release its HTTP connections.
    """

    def __init__(self, config: GGselV2Config | str | None = None) -> None:
        if isinstance(config, str):
            config = GGselV2Config(api_key=config)
        elif config is None:
            config = GGselV2Config()
        self._transport = V2Transport(config)
        self.offers = OffersAPI(self._transport)
        self.inventory = InventoryAPI(self._transport)
        self.options = OptionsAPI(self._transport)
        self.categories = CategoriesAPI(self._transport)
        self.jobs = JobsAPI(self._transport)
        self.chats = ChatsAPI(self._transport)
        self.pre_purchase_chats = PrePurchaseChatsAPI(self._transport)
        self.advertising = AdvertisingAPI(self._transport)

    async def start(self) -> None:
        await self._transport.start()

    async def close(self) -> None:
        await self._transport.close()

    async def __aenter__(self) -> Self:
        await self.start()
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        await self.close()
