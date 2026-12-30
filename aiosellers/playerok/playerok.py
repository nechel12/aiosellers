from __future__ import annotations

import asyncio
import inspect
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import aclosing
from dataclasses import dataclass
from typing import Any, TypeVar, cast, overload

from .api import AccountAPI, ChatAPI, DealAPI, GameAPI, ItemAPI, TransactionAPI
from .client_config import PlayerokClientConfig
from .core.config import PlayerokConfig
from .core.identity_map import IdentityMap
from .entities.chat import Chat
from .entities.deal import Deal
from .entities.game import Game
from .entities.item import Item, MyItem
from .entities.user import User
from .events import (
    DealConfirmedAutomaticallyEvent,
    DealConfirmedEvent,
    DealHasProblemEvent,
    DealProblemResolvedEvent,
    DealRolledBackEvent,
    DealStatusChangedEvent,
    ItemPaidEvent,
    ItemSentEvent,
    NewDealEvent,
    NewMessageEvent,
    NewReviewEvent,
    PlayerokEvent,
)
from .listener import EventListener
from .raw import RawAPI
from .schemas import EventTypes
from .transport import DEFAULT_DOWNLOAD_MAX_BYTES, PlayerokTransport

logger = logging.getLogger("aiosellers.playerok")

Handler = Callable[[PlayerokEvent], Awaitable[None]]
Predicate = Callable[[PlayerokEvent], bool]
TextFilter = str | Callable[[str | None], bool]
E = TypeVar("E", bound=PlayerokEvent)
TypedHandler = Callable[[E], Awaitable[None]]
TypedPredicate = Callable[[E], bool]
TypedDecorator = Callable[[TypedHandler[E]], TypedHandler[E]]


@dataclass(slots=True)
class _Handler:
    event_type: EventTypes
    fn: Handler
    text: TextFilter | None = None
    predicate: Predicate | None = None


@dataclass(slots=True)
class _IdentityMaps:
    users: IdentityMap[str, User]
    chats: IdentityMap[str, Chat]
    deals: IdentityMap[str, Deal]
    games: IdentityMap[str, Game]
    items: IdentityMap[str, Item | MyItem]


class Playerok:
    """High-level Playerok client with modular API."""

    platform = "playerok"

    def __init__(self, config: PlayerokClientConfig | str | None = None) -> None:
        """Initialize Playerok client.

        Args:
            config: Client configuration. Can be:
                - PlayerokClientConfig instance
                - str: access token (creates default config)
                - None: creates default config (expects PLAYEROK_ACCESS_TOKEN env var)
        """
        if isinstance(config, str):  # Access Token or Config
            config = PlayerokClientConfig(access_token=config)
        elif config is None:
            config = PlayerokClientConfig()

        self._config = config
        self._transport: PlayerokTransport | None = None
        self._raw: RawAPI | None = None
        self._use_identity_map = config.use_identity_map
        self._me_id: str | None = None
        self._polling_task: asyncio.Task | None = None
        self._listener: EventListener | None = None
        self._lifecycle_lock = asyncio.Lock()
        self._closing = False

        if self._use_identity_map:
            limit = config.identity_map_limit
            self._identity_maps = _IdentityMaps(
                users=IdentityMap(limit),
                chats=IdentityMap(limit),
                deals=IdentityMap(limit),
                games=IdentityMap(limit),
                items=IdentityMap(limit),
            )

        self.account = AccountAPI(self)
        self.chats = ChatAPI(self)
        self.deals = DealAPI(self)
        self.games = GameAPI(self)
        self.items = ItemAPI(self)
        self.transactions = TransactionAPI(self)
        self._handlers: list[_Handler] = []

        self.users = self.account

    @property
    def me_id(self) -> str | None:
        return self._me_id

    def _require_raw(self) -> RawAPI:
        if self._raw is None or self._transport is None:
            raise RuntimeError("Client is not started. Call start() or start_polling() first.")
        return self._raw

    def _require_me_id(self) -> str:
        if self._me_id is None:
            raise RuntimeError("Client is not started. Call start() or start_polling() first.")
        return self._me_id

    async def __aenter__(self) -> Playerok:
        await self.start()
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:  # noqa: ANN001
        await self.close()

    async def start(self) -> None:
        """Start the client."""
        async with self._lifecycle_lock:
            if self._transport is not None:
                return

            transport = PlayerokTransport(
                access_token=self._config.access_token,
                config=PlayerokConfig(
                    user_agent=self._config.user_agent,
                    request_timeout=self._config.request_timeout,
                    base_url=self._config.base_url,
                    proxy=self._config.proxy,
                    ws_url=self._config.ws_url,
                    ws_use_system_proxy=self._config.ws_use_system_proxy,
                ),
            )
            raw = RawAPI(transport)
            try:
                me = await raw.account.get_me()
            except BaseException:
                await transport.close()
                raise

            self._transport = transport
            self._raw = raw
            self._me_id = me.id

    async def close(self) -> None:
        """Close the client and stop an active listener."""
        async with self._lifecycle_lock:
            self._closing = True
            try:
                listener = self._listener
                if listener is not None:
                    await listener.aclose()
                if self._transport is None:
                    return

                await self._transport.close()
                self._transport = None
                self._raw = None
                self._me_id = None

                if self._use_identity_map:
                    self._identity_maps.users.clear()
                    self._identity_maps.chats.clear()
                    self._identity_maps.deals.clear()
                    self._identity_maps.games.clear()
                    self._identity_maps.items.clear()
            finally:
                self._listener = None
                self._closing = False

    async def download(
        self,
        url: str,
        *,
        max_bytes: int = DEFAULT_DOWNLOAD_MAX_BYTES,
        timeout: float | None = None,
    ) -> bytes:
        if self._transport is None:
            raise RuntimeError("Client is not started. Call start() or start_polling() first.")
        return await self._transport.download(url, max_bytes=max_bytes, timeout=timeout)

    def listen(
        self, *, messages: bool = True, reviews: bool = True, **listener_options: Any
    ) -> AsyncGenerator[PlayerokEvent, None]:
        """Low-level event stream; one active consumer per started client."""
        if self._transport is None or self._closing:
            raise RuntimeError("Client is not started. Call start() or start_polling() first.")
        listener_options.setdefault("state", self._config.state)
        listener_options.setdefault("include_own", self._config.include_own)

        async def stream() -> AsyncGenerator[PlayerokEvent, None]:
            if self._transport is None or self._closing:
                raise RuntimeError("Client is not started. Call start() or start_polling() first.")
            if self._listener is not None:
                raise RuntimeError("PlayerOK client already has an active event listener")
            listener = EventListener(self, **listener_options)
            self._listener = listener
            try:
                async with aclosing(listener.listen(messages=messages, reviews=reviews)) as events:
                    async for event in events:
                        yield event
            finally:
                if self._listener is listener:
                    self._listener = None

        return stream()

    async def start_polling(
        self,
        *,
        messages: bool = True,
        reviews: bool = True,
        **listener_options: Any,
    ) -> None:
        """Start the session and dispatch decorator handlers.

        The session is closed on normal completion or explicit :meth:`stop`.
        Unexpected event-feed failures are re-raised without closing the client so
        callers can retry with the same session instead of getting
        ``Client is not started`` on every following API call.
        """
        await self.start()
        if self._polling_task is not None or self._listener is not None:
            raise RuntimeError("PlayerOK client already has an active event listener")
        self._polling_task = asyncio.current_task()
        try:
            async with aclosing(
                self.listen(messages=messages, reviews=reviews, **listener_options)
            ) as events:
                async for event in events:
                    await self._dispatch(event)
        except asyncio.CancelledError:
            await self.close()
            raise
        except Exception:
            logger.exception("Playerok event feed stopped unexpectedly; session left open")
            raise
        else:
            await self.close()
        finally:
            self._polling_task = None

    def stop(self) -> None:
        """Stop the loop started by :meth:`start_polling` from another task."""
        task = self._polling_task
        if task is not None and task is not asyncio.current_task() and not task.done():
            task.cancel()

    def on(
        self,
        event_type: EventTypes,
        fn: Handler | Predicate | None = None,
        *,
        text: TextFilter | None = None,
    ):
        return self._on(event_type, fn, text=text)

    @overload
    def on_message(
        self, fn: None = None, *, text: TextFilter | None = None
    ) -> TypedDecorator[NewMessageEvent]: ...
    @overload
    def on_message(
        self, fn: TypedHandler[NewMessageEvent], *, text: TextFilter | None = None
    ) -> TypedHandler[NewMessageEvent]: ...
    @overload
    def on_message(
        self, fn: TypedPredicate[NewMessageEvent], *, text: TextFilter | None = None
    ) -> TypedDecorator[NewMessageEvent]: ...

    def on_message(
        self,
        fn: TypedHandler[NewMessageEvent] | TypedPredicate[NewMessageEvent] | None = None,
        *,
        text: TextFilter | None = None,
    ):
        return self._on(EventTypes.NEW_MESSAGE, cast(Handler | Predicate | None, fn), text=text)

    @overload
    def on_new_deal(
        self, fn: None = None, *, text: TextFilter | None = None
    ) -> TypedDecorator[NewDealEvent]: ...
    @overload
    def on_new_deal(
        self, fn: TypedHandler[NewDealEvent], *, text: TextFilter | None = None
    ) -> TypedHandler[NewDealEvent]: ...
    @overload
    def on_new_deal(
        self, fn: TypedPredicate[NewDealEvent], *, text: TextFilter | None = None
    ) -> TypedDecorator[NewDealEvent]: ...

    def on_new_deal(
        self,
        fn: TypedHandler[NewDealEvent] | TypedPredicate[NewDealEvent] | None = None,
        *,
        text: TextFilter | None = None,
    ):
        return self._on(EventTypes.NEW_DEAL, cast(Handler | Predicate | None, fn), text=text)

    @overload
    def on_new_review(
        self, fn: None = None, *, text: TextFilter | None = None
    ) -> TypedDecorator[NewReviewEvent]: ...
    @overload
    def on_new_review(
        self, fn: TypedHandler[NewReviewEvent], *, text: TextFilter | None = None
    ) -> TypedHandler[NewReviewEvent]: ...
    @overload
    def on_new_review(
        self, fn: TypedPredicate[NewReviewEvent], *, text: TextFilter | None = None
    ) -> TypedDecorator[NewReviewEvent]: ...

    def on_new_review(
        self,
        fn: TypedHandler[NewReviewEvent] | TypedPredicate[NewReviewEvent] | None = None,
        *,
        text: TextFilter | None = None,
    ):
        return self._on(EventTypes.NEW_REVIEW, cast(Handler | Predicate | None, fn), text=text)

    @overload
    def on_item_paid(
        self, fn: None = None, *, text: TextFilter | None = None
    ) -> TypedDecorator[ItemPaidEvent]: ...
    @overload
    def on_item_paid(
        self, fn: TypedHandler[ItemPaidEvent], *, text: TextFilter | None = None
    ) -> TypedHandler[ItemPaidEvent]: ...
    @overload
    def on_item_paid(
        self, fn: TypedPredicate[ItemPaidEvent], *, text: TextFilter | None = None
    ) -> TypedDecorator[ItemPaidEvent]: ...

    def on_item_paid(
        self,
        fn: TypedHandler[ItemPaidEvent] | TypedPredicate[ItemPaidEvent] | None = None,
        *,
        text: TextFilter | None = None,
    ):
        return self._on(EventTypes.ITEM_PAID, cast(Handler | Predicate | None, fn), text=text)

    @overload
    def on_item_sent(
        self, fn: None = None, *, text: TextFilter | None = None
    ) -> TypedDecorator[ItemSentEvent]: ...
    @overload
    def on_item_sent(
        self, fn: TypedHandler[ItemSentEvent], *, text: TextFilter | None = None
    ) -> TypedHandler[ItemSentEvent]: ...
    @overload
    def on_item_sent(
        self, fn: TypedPredicate[ItemSentEvent], *, text: TextFilter | None = None
    ) -> TypedDecorator[ItemSentEvent]: ...

    def on_item_sent(
        self,
        fn: TypedHandler[ItemSentEvent] | TypedPredicate[ItemSentEvent] | None = None,
        *,
        text: TextFilter | None = None,
    ):
        return self._on(EventTypes.ITEM_SENT, cast(Handler | Predicate | None, fn), text=text)

    @overload
    def on_deal_confirmed(
        self, fn: None = None, *, text: TextFilter | None = None
    ) -> TypedDecorator[DealConfirmedEvent]: ...
    @overload
    def on_deal_confirmed(
        self, fn: TypedHandler[DealConfirmedEvent], *, text: TextFilter | None = None
    ) -> TypedHandler[DealConfirmedEvent]: ...
    @overload
    def on_deal_confirmed(
        self, fn: TypedPredicate[DealConfirmedEvent], *, text: TextFilter | None = None
    ) -> TypedDecorator[DealConfirmedEvent]: ...

    def on_deal_confirmed(
        self,
        fn: TypedHandler[DealConfirmedEvent] | TypedPredicate[DealConfirmedEvent] | None = None,
        *,
        text: TextFilter | None = None,
    ):
        return self._on(EventTypes.DEAL_CONFIRMED, cast(Handler | Predicate | None, fn), text=text)

    @overload
    def on_deal_confirmed_automatically(
        self, fn: None = None, *, text: TextFilter | None = None
    ) -> TypedDecorator[DealConfirmedAutomaticallyEvent]: ...
    @overload
    def on_deal_confirmed_automatically(
        self, fn: TypedHandler[DealConfirmedAutomaticallyEvent], *, text: TextFilter | None = None
    ) -> TypedHandler[DealConfirmedAutomaticallyEvent]: ...
    @overload
    def on_deal_confirmed_automatically(
        self, fn: TypedPredicate[DealConfirmedAutomaticallyEvent], *, text: TextFilter | None = None
    ) -> TypedDecorator[DealConfirmedAutomaticallyEvent]: ...

    def on_deal_confirmed_automatically(
        self,
        fn: TypedHandler[DealConfirmedAutomaticallyEvent]
        | TypedPredicate[DealConfirmedAutomaticallyEvent]
        | None = None,
        *,
        text: TextFilter | None = None,
    ):
        return self._on(
            EventTypes.DEAL_CONFIRMED_AUTOMATICALLY, cast(Handler | Predicate | None, fn), text=text
        )

    @overload
    def on_deal_rolled_back(
        self, fn: None = None, *, text: TextFilter | None = None
    ) -> TypedDecorator[DealRolledBackEvent]: ...
    @overload
    def on_deal_rolled_back(
        self, fn: TypedHandler[DealRolledBackEvent], *, text: TextFilter | None = None
    ) -> TypedHandler[DealRolledBackEvent]: ...
    @overload
    def on_deal_rolled_back(
        self, fn: TypedPredicate[DealRolledBackEvent], *, text: TextFilter | None = None
    ) -> TypedDecorator[DealRolledBackEvent]: ...

    def on_deal_rolled_back(
        self,
        fn: TypedHandler[DealRolledBackEvent] | TypedPredicate[DealRolledBackEvent] | None = None,
        *,
        text: TextFilter | None = None,
    ):
        return self._on(
            EventTypes.DEAL_ROLLED_BACK, cast(Handler | Predicate | None, fn), text=text
        )

    @overload
    def on_deal_has_problem(
        self, fn: None = None, *, text: TextFilter | None = None
    ) -> TypedDecorator[DealHasProblemEvent]: ...
    @overload
    def on_deal_has_problem(
        self, fn: TypedHandler[DealHasProblemEvent], *, text: TextFilter | None = None
    ) -> TypedHandler[DealHasProblemEvent]: ...
    @overload
    def on_deal_has_problem(
        self, fn: TypedPredicate[DealHasProblemEvent], *, text: TextFilter | None = None
    ) -> TypedDecorator[DealHasProblemEvent]: ...

    def on_deal_has_problem(
        self,
        fn: TypedHandler[DealHasProblemEvent] | TypedPredicate[DealHasProblemEvent] | None = None,
        *,
        text: TextFilter | None = None,
    ):
        return self._on(
            EventTypes.DEAL_HAS_PROBLEM, cast(Handler | Predicate | None, fn), text=text
        )

    @overload
    def on_deal_problem_resolved(
        self, fn: None = None, *, text: TextFilter | None = None
    ) -> TypedDecorator[DealProblemResolvedEvent]: ...
    @overload
    def on_deal_problem_resolved(
        self, fn: TypedHandler[DealProblemResolvedEvent], *, text: TextFilter | None = None
    ) -> TypedHandler[DealProblemResolvedEvent]: ...
    @overload
    def on_deal_problem_resolved(
        self, fn: TypedPredicate[DealProblemResolvedEvent], *, text: TextFilter | None = None
    ) -> TypedDecorator[DealProblemResolvedEvent]: ...

    def on_deal_problem_resolved(
        self,
        fn: TypedHandler[DealProblemResolvedEvent]
        | TypedPredicate[DealProblemResolvedEvent]
        | None = None,
        *,
        text: TextFilter | None = None,
    ):
        return self._on(
            EventTypes.DEAL_PROBLEM_RESOLVED, cast(Handler | Predicate | None, fn), text=text
        )

    @overload
    def on_deal_status_changed(
        self, fn: None = None, *, text: TextFilter | None = None
    ) -> TypedDecorator[DealStatusChangedEvent]: ...
    @overload
    def on_deal_status_changed(
        self, fn: TypedHandler[DealStatusChangedEvent], *, text: TextFilter | None = None
    ) -> TypedHandler[DealStatusChangedEvent]: ...
    @overload
    def on_deal_status_changed(
        self, fn: TypedPredicate[DealStatusChangedEvent], *, text: TextFilter | None = None
    ) -> TypedDecorator[DealStatusChangedEvent]: ...

    def on_deal_status_changed(
        self,
        fn: TypedHandler[DealStatusChangedEvent]
        | TypedPredicate[DealStatusChangedEvent]
        | None = None,
        *,
        text: TextFilter | None = None,
    ):
        return self._on(
            EventTypes.DEAL_STATUS_CHANGED, cast(Handler | Predicate | None, fn), text=text
        )

    def _on(
        self,
        event_type: EventTypes,
        fn: Handler | Predicate | None = None,
        *,
        text: TextFilter | None = None,
    ):
        def register(func: Handler, predicate: Predicate | None = None) -> Handler:
            self._handlers.append(
                _Handler(event_type=event_type, fn=func, text=text, predicate=predicate)
            )
            return func

        if fn is None:
            return register
        if inspect.iscoroutinefunction(fn):
            return register(cast(Handler, fn))
        return lambda func: register(func, predicate=cast(Predicate, fn))

    async def _dispatch(self, event: PlayerokEvent) -> None:
        if event.type is EventTypes.CHAT_INITIALIZED:
            return
        handlers: list[_Handler] = []
        for handler in list(self._handlers):
            if handler.event_type != event.type:
                continue
            if handler.text is not None:
                message = getattr(event, "message", None)
                text = message.text if message is not None else None
                try:
                    matched = handler.text(text) if callable(handler.text) else text == handler.text
                except Exception:
                    logger.exception("Event text filter failed")
                    continue
                if not matched:
                    continue
            if handler.predicate is not None:
                try:
                    if not handler.predicate(event):
                        continue
                except Exception:
                    logger.exception("Event filter failed")
                    continue
            handlers.append(handler)
        if not handlers:
            return

        timeout = self._config.handler_timeout
        limit = asyncio.Semaphore(max(1, self._config.max_concurrent_handlers))

        async def run(handler: _Handler) -> None:
            async with limit:
                try:
                    coro = handler.fn(event)
                    if timeout is not None and timeout > 0:
                        await asyncio.wait_for(coro, timeout)
                    else:
                        await coro
                except TimeoutError:
                    logger.warning("Event handler timed out after %s seconds", timeout)
                except Exception:
                    logger.exception("Event handler failed")

        await asyncio.gather(*(run(handler) for handler in handlers))
