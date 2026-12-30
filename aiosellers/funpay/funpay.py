from __future__ import annotations

import asyncio
import inspect
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import aclosing
from dataclasses import dataclass, fields
from typing import Any, cast

from .api import AccountAPI, CategoryAPI, ChatAPI, FinanceAPI, LotAPI, OrderAPI
from .client_config import FunPayClientConfig
from .core.identity_map import IdentityMap
from .entities.category import Category
from .entities.chat import Chat
from .entities.lot import Lot, MyLot
from .entities.order import Order
from .entities.user import User
from .events import FunPayEvent
from .listener import EventListener, message_events
from .raw import RawAPI
from .schemas import EventTypes
from .transport import FunPayTransport

logger = logging.getLogger("aiosellers.funpay")

Handler = Callable[[FunPayEvent], Awaitable[None]]
Predicate = Callable[[FunPayEvent], bool]
TextFilter = str | Callable[[str | None], bool]

_SKIP = {
    EventTypes.INITIAL_CHAT,
    EventTypes.INITIAL_ORDER,
    EventTypes.INITIAL_PURCHASE,
}


@dataclass(slots=True)
class _Handler:
    event_type: EventTypes
    fn: Handler
    text: TextFilter | None = None
    predicate: Predicate | None = None
    stars: int | None = None


@dataclass(slots=True)
class _IdentityMaps:
    users: IdentityMap[int, User]
    chats: IdentityMap[int, Chat]
    orders: IdentityMap[str, Order]
    lots: IdentityMap[str, Lot | MyLot]
    categories: IdentityMap[int, Category]


class FunPay:
    """High-level FunPay client."""

    platform = "funpay"

    def __init__(self, config: FunPayClientConfig | str | None = None) -> None:
        if isinstance(config, str):
            config = FunPayClientConfig(golden_key=config)
        elif config is None:
            config = FunPayClientConfig()
        self._config = config
        self._transport: FunPayTransport | None = None
        self._raw: RawAPI | None = None
        self._listener: EventListener | None = None
        self._listeners: set[EventListener] = set()
        self._use_identity_map = config.use_identity_map
        self._account_id: int | None = None
        self._polling_task: asyncio.Task | None = None
        self._lifecycle_lock = asyncio.Lock()
        if self._use_identity_map:
            limit = config.identity_map_limit
            self._identity_maps = _IdentityMaps(
                users=IdentityMap(limit),
                chats=IdentityMap(limit),
                orders=IdentityMap(limit),
                lots=IdentityMap(limit),
                categories=IdentityMap(limit),
            )
        self.account = AccountAPI(self)
        self.chats = ChatAPI(self)
        self.orders = OrderAPI(self)
        self.lots = LotAPI(self)
        self.categories = CategoryAPI(self)
        self.finance = FinanceAPI(self)
        self.users = self.account
        self._handlers: list[_Handler] = []

    @property
    def account_id(self) -> int | None:
        return self._account_id

    def remember(self, bucket: str, key, entity, *, partial: bool = False):
        """Remember an entity and return the identity-mapped instance.

        ``partial=True`` is used for shortcut objects (chat/order list rows):
        only non-None fields are copied, so a later list refresh cannot wipe
        details that were loaded by a full ``get()`` call.
        """
        entity._client = self
        if not self._use_identity_map:
            return entity
        cache = getattr(self._identity_maps, bucket)
        current = cache.get(key)
        if current is None or type(current) is not type(entity):
            return cache.set(key, entity)
        for item in fields(entity):
            if item.name.startswith("_"):
                continue
            value = getattr(entity, item.name)
            if partial and value is None:
                continue
            if partial and item.default is False and value is False:
                continue
            setattr(current, item.name, value)
        return current

    def cached(self, bucket: str, key):
        if not self._use_identity_map:
            return None
        return getattr(self._identity_maps, bucket).get(key)

    async def __aenter__(self) -> FunPay:
        await self.start()
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:  # noqa: ANN001
        await self.close()

    async def start(self) -> None:
        async with self._lifecycle_lock:
            if self._transport is not None:
                return
            transport = FunPayTransport(self._config)
            try:
                await transport.refresh_profile()
            except BaseException:
                await transport.close()
                raise
            self._transport = transport
            self._raw = RawAPI(transport)
            self._account_id = transport.account_id

    async def close(self) -> None:
        async with self._lifecycle_lock:
            transport = self._transport
            listeners = set(self._listeners)
            if self._listener is not None:
                listeners.add(self._listener)
            for listener in listeners:
                listener.control.stop()
            self._listeners.clear()
            self._transport = None
            self._raw = None
            self._account_id = None
            self._listener = None
            await asyncio.gather(*(listener.control.aclose() for listener in listeners))
            if self._use_identity_map:
                self._identity_maps.users.clear()
                self._identity_maps.chats.clear()
                self._identity_maps.orders.clear()
                self._identity_maps.lots.clear()
                self._identity_maps.categories.clear()
            if transport is not None:
                await transport.close()

    def listen(
        self,
        *,
        messages: bool = True,
        orders: bool = True,
        purchases: bool = True,
        reviews: bool = True,
        interval: float | None = None,
        **listener_options: Any,
    ) -> AsyncGenerator[FunPayEvent, None]:
        transport = self._transport
        if transport is None:
            raise RuntimeError("Client is not started. Call start() or start_polling() first.")
        listener_options.setdefault("state", self._config.state)

        async def read() -> AsyncGenerator[FunPayEvent, None]:
            if self._transport is not transport:
                return
            listener = EventListener(self, **listener_options)
            self._listeners.add(listener)
            try:
                async with aclosing(
                    listener.listen(
                        messages=messages,
                        orders=orders,
                        purchases=purchases,
                        reviews=reviews,
                        interval=interval,
                    )
                ) as source:
                    async for event in source:
                        yield event
            finally:
                self._listeners.discard(listener)
                if self._listener is listener:
                    self._listener = next(iter(self._listeners), None)

        return read()

    async def start_polling(
        self,
        *,
        messages: bool = True,
        orders: bool = True,
        purchases: bool = True,
        reviews: bool = True,
        **listener_options: Any,
    ) -> None:
        """Start the session and dispatch decorator handlers until :meth:`stop`."""
        await self.start()
        self._polling_task = asyncio.current_task()
        try:
            async for event in self.listen(
                messages=messages,
                orders=orders,
                purchases=purchases,
                reviews=reviews,
                **listener_options,
            ):
                await self._dispatch(event)
        finally:
            self._polling_task = None
            await self.close()

    def stop(self) -> None:
        """Stop the loop started by :meth:`start_polling` from another task."""
        task = self._polling_task
        if task is not None and task is not asyncio.current_task() and not task.done():
            task.cancel()

    async def replay_messages(
        self,
        *,
        chat_id: int | None = None,
        limit: int | None = None,
        reviews: bool = True,
    ):
        """Yield saved chat messages as events, oldest id first.

        Loads up to 100 recent messages per chat and pages back when needed.
        ``limit`` keeps the newest messages of that merged timeline.
        A review notice yields ``NewMessageEvent`` and then the review event,
        same as live polling.
        """
        if self._transport is None:
            raise RuntimeError("Client is not started. Call start() or start_polling() first.")
        if limit is not None and limit <= 0:
            return
        if chat_id is None:
            chats = await self.chats.list()
        else:
            chats = [await self.chats.get(chat_id)]
        collected: list[tuple[Chat, Any]] = []
        for chat in chats:
            try:
                messages = await self.chats.messages.list(chat.id, limit=100)
            except Exception:
                logger.exception("FunPay backtest history failed for chat %s", chat.id)
                continue
            collected.extend((chat, message) for message in messages)
        collected.sort(key=lambda item: item[1].id)
        if limit is not None:
            collected = collected[-limit:]
        for chat, message in collected:
            for event in message_events(self, chat, message, reviews=reviews):
                yield event

    async def backtest_messages(
        self,
        *,
        chat_id: int | None = None,
        limit: int | None = None,
        reviews: bool = True,
    ) -> None:
        """Dispatch replayed chat history through the registered handlers."""
        own_session = self._transport is None
        if own_session:
            await self.start()
        try:
            async for event in self.replay_messages(chat_id=chat_id, limit=limit, reviews=reviews):
                await self._dispatch(event)
        finally:
            if own_session:
                await self.close()

    def on(
        self,
        event_type: EventTypes,
        fn: Handler | Predicate | None = None,
        *,
        text: TextFilter | None = None,
    ):
        return self._on(event_type, fn, text=text)

    def on_message(self, fn: Handler | Predicate | None = None, *, text: TextFilter | None = None):
        return self._on(EventTypes.NEW_MESSAGE, fn, text=text)

    def on_new_order(
        self, fn: Handler | Predicate | None = None, *, text: TextFilter | None = None
    ):
        return self._on(EventTypes.NEW_ORDER, fn, text=text)

    def on_order_status_changed(
        self, fn: Handler | Predicate | None = None, *, text: TextFilter | None = None
    ):
        return self._on(EventTypes.ORDER_STATUS_CHANGED, fn, text=text)

    def on_order_closed(
        self, fn: Handler | Predicate | None = None, *, text: TextFilter | None = None
    ):
        return self._on(EventTypes.ORDER_CLOSED, fn, text=text)

    def on_order_refunded(
        self, fn: Handler | Predicate | None = None, *, text: TextFilter | None = None
    ):
        return self._on(EventTypes.ORDER_REFUNDED, fn, text=text)

    def on_order_partially_refunded(
        self, fn: Handler | Predicate | None = None, *, text: TextFilter | None = None
    ):
        return self._on(EventTypes.ORDER_PARTIALLY_REFUNDED, fn, text=text)

    def on_new_purchase(
        self, fn: Handler | Predicate | None = None, *, text: TextFilter | None = None
    ):
        return self._on(EventTypes.NEW_PURCHASE, fn, text=text)

    def on_purchase_status_changed(
        self, fn: Handler | Predicate | None = None, *, text: TextFilter | None = None
    ):
        return self._on(EventTypes.PURCHASE_STATUS_CHANGED, fn, text=text)

    def on_purchase_closed(
        self, fn: Handler | Predicate | None = None, *, text: TextFilter | None = None
    ):
        return self._on(EventTypes.PURCHASE_CLOSED, fn, text=text)

    def on_purchase_refunded(
        self, fn: Handler | Predicate | None = None, *, text: TextFilter | None = None
    ):
        return self._on(EventTypes.PURCHASE_REFUNDED, fn, text=text)

    def on_new_review(
        self,
        fn: Handler | Predicate | None = None,
        *,
        text: TextFilter | None = None,
        stars: int | None = None,
    ):
        return self._on(EventTypes.NEW_REVIEW, fn, text=text, stars=stars)

    def on_review_changed(
        self, fn: Handler | Predicate | None = None, *, text: TextFilter | None = None
    ):
        return self._on(EventTypes.REVIEW_CHANGED, fn, text=text)

    def on_review_deleted(
        self, fn: Handler | Predicate | None = None, *, text: TextFilter | None = None
    ):
        return self._on(EventTypes.REVIEW_DELETED, fn, text=text)

    def on_last_chat_message_changed(
        self, fn: Handler | Predicate | None = None, *, text: TextFilter | None = None
    ):
        return self._on(EventTypes.LAST_CHAT_MESSAGE_CHANGED, fn, text=text)

    def on_chats_list_changed(
        self, fn: Handler | Predicate | None = None, *, text: TextFilter | None = None
    ):
        return self._on(EventTypes.CHATS_LIST_CHANGED, fn, text=text)

    def on_orders_list_changed(
        self, fn: Handler | Predicate | None = None, *, text: TextFilter | None = None
    ):
        return self._on(EventTypes.ORDERS_LIST_CHANGED, fn, text=text)

    def on_purchases_list_changed(
        self, fn: Handler | Predicate | None = None, *, text: TextFilter | None = None
    ):
        return self._on(EventTypes.PURCHASES_LIST_CHANGED, fn, text=text)

    def _on(
        self,
        event_type: EventTypes,
        fn: Handler | Predicate | None = None,
        *,
        text: TextFilter | None = None,
        stars: int | None = None,
    ):
        def register(func: Handler, predicate: Predicate | None = None) -> Handler:
            self._handlers.append(
                _Handler(
                    event_type=event_type,
                    fn=func,
                    text=text,
                    predicate=predicate,
                    stars=stars,
                )
            )
            return func

        if fn is None:
            return register
        if inspect.iscoroutinefunction(fn):
            return register(cast(Handler, fn))
        return lambda func: register(func, predicate=cast(Predicate, fn))

    async def _dispatch(self, event: FunPayEvent) -> None:
        if event.type in _SKIP:
            return
        stars = None
        star_failed = False
        if event.type is EventTypes.NEW_REVIEW and any(
            handler.stars is not None and handler.event_type is EventTypes.NEW_REVIEW
            for handler in self._handlers
        ):
            try:
                order_id = getattr(event, "order_id", None)
                if order_id is None:
                    raise ValueError("review event has no order id")
                order = await self.orders.get(str(order_id), force_refresh=True)
                stars = order.review.stars if order.review is not None else None
            except Exception:
                logger.exception("Review star lookup failed")
                if self._config.raise_handler_errors:
                    raise
                star_failed = True
        handlers: list[_Handler] = []
        for handler in list(self._handlers):
            if handler.event_type != event.type:
                continue
            if handler.stars is not None and (star_failed or stars != handler.stars):
                continue
            if handler.text is not None:
                text = _event_text(event)
                try:
                    matched = handler.text(text) if callable(handler.text) else text == handler.text
                except Exception:
                    logger.exception("Event text filter failed")
                    if self._config.raise_handler_errors:
                        raise
                    continue
                if not matched:
                    continue
            if handler.predicate is not None:
                try:
                    if not handler.predicate(event):
                        continue
                except Exception:
                    logger.exception("Event filter failed")
                    if self._config.raise_handler_errors:
                        raise
                    continue
            handlers.append(handler)
        if not handlers:
            return

        timeout = self._config.handler_timeout
        limit = asyncio.Semaphore(max(1, self._config.max_concurrent_handlers))

        async def run(handler: _Handler) -> Exception | None:
            async with limit:
                try:
                    coro = handler.fn(event)
                    if timeout is not None and timeout > 0:
                        await asyncio.wait_for(coro, timeout)
                    else:
                        await coro
                except TimeoutError as exc:
                    logger.warning("Event handler timed out after %s seconds", timeout)
                    return exc
                except Exception as exc:
                    logger.exception("Event handler failed")
                    return exc
                return None

        failures = await asyncio.gather(*(run(handler) for handler in handlers))
        if self._config.raise_handler_errors:
            errors = [exc for exc in failures if exc is not None]
            if errors:
                raise ExceptionGroup("FunPay event handlers failed", errors)


def _event_text(event: Any) -> str | None:
    order = getattr(event, "order", None)
    message = getattr(event, "message", None)
    if order is not None and message is None:
        return order.description
    if message is not None:
        return message.text
    return None
