from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, AsyncGenerator

from pydantic import ValidationError

from ..core.polling import PollControl
from ..core.state import StateStore
from .core.exceptions import RateLimitedError, RequestFailedError, UnauthorizedError
from .entities.chat import Chat
from .events import InitialChatEvent, NewMessageEvent, NewReviewEvent, NewSaleEvent
from .schemas import ChatItem, ChatMessageSchema

if TYPE_CHECKING:
    from .ggsel import GGsel

logger = logging.getLogger("aiosellers.ggsel.listener")


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _iso(value: datetime | None) -> str | None:
    return None if value is None else _as_utc(value).isoformat()


@dataclass(slots=True)
class _ChatState:
    last_id: int = 0
    last_at: str | None = None
    count: int | None = None
    pending: bool = False  # bounded history scan must resume even if metadata is unchanged


class EventListener:
    """Polling event feed for GGsel.

    GGsel has no webhooks in the V1 seller API, so chats, sales and reviews are
    polled. Chat message ids and known sale/review ids are persisted in a
    :class:`StateStore` to avoid duplicates across process restarts.
    """

    def __init__(
        self,
        client: GGsel,
        *,
        state: StateStore | None = None,
        chats_page_size: int = 50,
        chat_page_limit: int = 5,
        history_limit: int = 100,
        history_batches: int = 10,
        history_grace_seconds: float = 300.0,
        sales_top: int = 100,
        reviews_page_size: int = 50,
        review_page_limit: int = 10,
        state_limit: int = 1000,
        include_own: bool = False,
    ) -> None:
        self.client = client
        self.state = state
        self.chats_page_size = max(1, min(100, chats_page_size))
        self.chat_page_limit = max(1, chat_page_limit)
        self.history_limit = max(1, min(100, history_limit))
        self.history_batches = max(1, history_batches)
        self.history_grace_seconds = history_grace_seconds
        self.sales_top = max(1, min(100, sales_top))
        self.reviews_page_size = max(1, min(100, reviews_page_size))
        self.review_page_limit = max(1, review_page_limit)
        self.state_limit = max(1, state_limit)
        self._sales_limit = max(self.state_limit, self.sales_top)
        self._reviews_limit = max(self.state_limit, self.reviews_page_size * self.review_page_limit)
        self.include_own = include_own
        self.control = PollControl()

        self._chats: dict[int, _ChatState] = {}
        self._chats_ready = False
        self._sales: list[int] = []
        self._sales_ready = False
        self._reviews: list[int] = []
        self._reviews_ready = False

        self._state_loaded = False
        self._state_key: str | None = None
        self._state_dirty = False
        self._state_version = 0
        self._state_lock = asyncio.Lock()
        self._tick_lock = asyncio.Lock()

    async def listen(
        self,
        *,
        messages: bool = True,
        sales: bool = True,
        reviews: bool = True,
        interval: float | None = None,
    ) -> AsyncGenerator[Any, None]:
        pause = max(0.1, self.client._config.poll_interval if interval is None else interval)
        while not self.control.stopped:
            started = time.monotonic()
            events = await self.control.poll(
                self.tick(messages=messages, sales=sales, reviews=reviews, persist=False)
            )
            for event in events:
                if self.control.stopped:
                    return
                yield event
            if self.control.stopped:
                return
            await self._save_state()
            remain = pause - (time.monotonic() - started)
            if remain > 0:
                await self.control.wait(remain)

    async def tick(
        self,
        *,
        messages: bool = True,
        sales: bool = True,
        reviews: bool = True,
        persist: bool = True,
    ) -> list[Any]:
        async with self._tick_lock:
            return await self._tick(
                messages=messages, sales=sales, reviews=reviews, persist=persist
            )

    async def _tick(
        self, *, messages: bool, sales: bool, reviews: bool, persist: bool
    ) -> list[Any]:
        if self.client._transport is None:
            raise RuntimeError("Client is not started. Call start() or start_polling() first.")
        if not await self._ensure_state_loaded():
            return []

        # Roll back checkpoint changes for events that cannot be returned.
        before_tick = self._checkpoint()
        events: list[Any] = []
        try:
            for enabled, collect in (
                (messages, self._chat_events),
                (sales, self._sale_events),
                (reviews, self._review_events),
            ):
                if not enabled:
                    continue
                before_collector = self._checkpoint()
                try:
                    events.extend(await collect())
                except UnauthorizedError:
                    raise
                except RateLimitedError:
                    self._rollback(before_collector)
                    logger.warning("GGsel rate limited while polling")
                    break
                except (RequestFailedError, ValidationError) as exc:
                    self._rollback(before_collector)
                    logger.warning("GGsel poll failed: %s", exc)
                except Exception:
                    self._rollback(before_collector)
                    logger.exception("GGsel poll collector failed")
        except BaseException:
            self._rollback(before_tick)
            raise
        if persist:
            await self._save_state()
        return events

    def _checkpoint(self) -> tuple[dict[str, Any], bool, int]:
        return self._snapshot(), self._state_dirty, self._state_version

    def _rollback(self, checkpoint: tuple[dict[str, Any], bool, int]) -> None:
        snapshot, self._state_dirty, self._state_version = checkpoint
        self._restore_state(snapshot)

    async def _chat_events(self) -> list[Any]:
        items = await self._chat_items()
        active = {item.id_i for item in items}
        events: list[Any] = []

        if not self._chats_ready:
            self._chats_ready = True
            self._mark_state_dirty()
            for item in items:
                try:
                    state = await self._baseline_chat(item)
                except (RateLimitedError, RequestFailedError, ValidationError) as exc:
                    logger.warning("GGsel chat %s baseline failed: %s", item.id_i, exc)
                    continue
                chat = self.client.chats._to_chat(item)
                events.append(InitialChatEvent(client=self.client, chat=chat))
                self._chats[item.id_i] = state
            self._prune_chat_state(active)
            return events

        changed = False
        for item in items:
            known = self._chats.get(item.id_i)
            if known is None:
                chat = self.client.chats._to_chat(item)
                try:
                    state, new_events = await self._new_chat_state(item, chat)
                except (RateLimitedError, RequestFailedError, ValidationError) as exc:
                    logger.warning("GGsel chat %s history failed: %s", item.id_i, exc)
                    continue
                events.append(InitialChatEvent(client=self.client, chat=chat))
                events.extend(new_events)
                self._chats[item.id_i] = state
                changed = True
                continue

            if not self._chat_changed(item, known):
                continue

            try:
                rows, pending = await self._messages_after(item.id_i, known.last_id)
            except (RateLimitedError, RequestFailedError, ValidationError) as exc:
                logger.warning("GGsel chat %s history failed: %s", item.id_i, exc)
                continue

            chat = self.client.chats._to_chat(item)
            for row in rows:
                if row.seller and not self.include_own:
                    continue
                message = self.client.chats._to_message(row, item.id_i)
                events.append(NewMessageEvent(client=self.client, chat=chat, message=message))
            last_id = max((row.id for row in rows), default=known.last_id)
            if last_id > known.last_id:
                known.last_id = last_id
            known.pending = pending
            known.last_at = _iso(item.last_message)
            known.count = item.cnt_msg
            changed = True

        pruned = self._prune_chat_state(active)
        if changed or pruned:
            self._mark_state_dirty()
        return events

    def _prune_chat_state(self, active: set[int]) -> bool:
        # Hold a cursor for every chat in the current scan. A smaller state
        # limit may evict inactive chats, but must not make this scan churn.
        limit = max(self.state_limit, len(active))
        pruned = False
        for chat_id in tuple(self._chats):
            if len(self._chats) <= limit:
                break
            if chat_id not in active:
                del self._chats[chat_id]
                pruned = True
        return pruned

    async def _new_chat_state(self, item: ChatItem, chat: Chat) -> tuple[_ChatState, list[Any]]:
        if not self._recent(item.last_message):
            return await self._baseline_chat(item), []

        rows, pending = await self._messages_after(item.id_i, 0)
        events: list[Any] = []
        for row in rows:
            if row.seller and not self.include_own:
                continue
            if not self._recent(row.date_written):
                continue
            message = self.client.chats._to_message(row, item.id_i)
            events.append(NewMessageEvent(client=self.client, chat=chat, message=message))
        state = _ChatState(
            last_id=max((row.id for row in rows), default=0),
            last_at=_iso(item.last_message),
            count=item.cnt_msg,
            pending=pending,
        )
        return state, events

    async def _chat_items(self) -> list[ChatItem]:
        raw = self.client._require_raw()
        items: list[ChatItem] = []
        seen: set[int] = set()
        page = 1
        while page <= self.chat_page_limit:
            response = await raw.chats.list_chats(page=page, page_size=self.chats_page_size)
            for item in response.items:
                if item.id_i not in seen:
                    seen.add(item.id_i)
                    items.append(item)
            if response.cnt_pages is not None and page >= response.cnt_pages:
                break
            if not response.items and response.cnt_pages is None:
                break
            page += 1
        if page > self.chat_page_limit:
            logger.warning(
                "GGsel chat list reached the configured page limit (%s); older chats are not polled",
                self.chat_page_limit,
            )
        return items

    async def _baseline_chat(self, item: ChatItem) -> _ChatState:
        if item.cnt_msg == 0:
            return _ChatState(last_at=_iso(item.last_message), count=item.cnt_msg)
        rows = await self._client_history(item.id_i, from_id=None, count=self.history_limit)
        return _ChatState(
            last_id=max((row.id for row in rows), default=0),
            last_at=_iso(item.last_message),
            count=item.cnt_msg,
        )

    async def _messages_after(
        self, chat_id: int, last_id: int
    ) -> tuple[list[ChatMessageSchema], bool]:
        collected: dict[int, ChatMessageSchema] = {}
        cursor = last_id
        pending = False
        for _ in range(self.history_batches):
            rows = await self._client_history(
                chat_id,
                from_id=cursor or None,
                newer=True if cursor else None,
                count=self.history_limit,
            )
            if not rows:
                break
            fresh = [row for row in rows if row.id > cursor]
            if not fresh:
                break
            for row in fresh:
                collected[row.id] = row
            cursor = max(collected)
        else:
            # Exhausting the work budget is not proof the history is exhausted.
            pending = True
        return [collected[key] for key in sorted(collected)], pending

    async def _client_history(
        self,
        chat_id: int,
        *,
        from_id: int | None,
        count: int,
        newer: bool | None = None,
    ) -> list[ChatMessageSchema]:
        return await self.client._require_raw().chats.history(
            chat_id,
            from_id=from_id,
            newer=newer,
            count=count,
        )

    def _chat_changed(self, item: ChatItem, known: _ChatState) -> bool:
        if known.pending or item.cnt_new:
            return True
        if item.cnt_msg is not None and known.count is not None and item.cnt_msg != known.count:
            return True
        last_at = _iso(item.last_message)
        return last_at is not None and last_at != known.last_at

    async def _sale_events(self) -> list[Any]:
        response = await self.client._require_raw().sales.last_sales(
            top=self.sales_top,
            seller_id=self.client.seller_id,
        )
        rows = list({row.invoice_id: row for row in response.sales}.values())
        ids = [row.invoice_id for row in rows]
        if not self._sales_ready:
            self._sales = ids[: self._sales_limit]
            self._sales_ready = True
            self._mark_state_dirty()
            return []

        known = set(self._sales)
        fresh = [row for row in rows if row.invoice_id not in known]
        if not fresh:
            return []
        seen = set(ids)
        if len(fresh) >= self.sales_top:
            logger.warning(
                "GGsel returned a full sales window (%s); newer sales may hide older ones",
                self.sales_top,
            )
        self._sales = (ids + [sale_id for sale_id in self._sales if sale_id not in seen])[
            : self._sales_limit
        ]
        self._mark_state_dirty()
        fresh.sort(key=lambda row: (row.date.timestamp() if row.date else 0.0, row.invoice_id))
        return [
            NewSaleEvent(client=self.client, sale=self.client.sales._to_sale(row)) for row in fresh
        ]

    async def _review_events(self) -> list[Any]:
        service = self.client._require_raw().reviews
        response = await service.reviews(page=1, count=self.reviews_page_size)
        by_id = {row.id: row for row in response.reviews}
        rows = list(by_id.values())
        ids = list(by_id)
        if not self._reviews_ready:
            self._reviews = ids[: self._reviews_limit]
            self._reviews_ready = True
            self._mark_state_dirty()
            return []

        known = set(self._reviews)
        page = 1
        while (
            len(response.reviews) >= self.reviews_page_size
            and page < self.review_page_limit
            and (response.total_pages is None or page < response.total_pages)
            and not any(row.id in known for row in response.reviews)
        ):
            page += 1
            response = await service.reviews(page=page, count=self.reviews_page_size)
            for row in response.reviews:
                by_id.setdefault(row.id, row)
            rows = list(by_id.values())
            ids = list(by_id)

        fresh = [row for row in rows if row.id not in known]
        if not fresh:
            return []
        if len(fresh) >= self.reviews_page_size * self.review_page_limit:
            logger.warning(
                "GGsel review burst reached the configured page limit; some older reviews may be missing"
            )
        seen = set(ids)
        self._reviews = (ids + [review_id for review_id in self._reviews if review_id not in seen])[
            : self._reviews_limit
        ]
        self._mark_state_dirty()
        fresh.sort(key=lambda row: row.id)
        return [
            NewReviewEvent(client=self.client, review=self.client.reviews._to_review(row))
            for row in fresh
        ]

    def _recent(self, value: datetime | None) -> bool:
        if value is None:
            return False
        age = (datetime.now(timezone.utc) - _as_utc(value)).total_seconds()
        return age <= self.history_grace_seconds

    def _mark_state_dirty(self) -> None:
        self._state_dirty = True
        self._state_version += 1

    async def _ensure_state_loaded(self) -> bool:
        if self.state is None or self._state_loaded:
            return True
        seller_id = self.client.seller_id
        if seller_id is None:
            return True
        self._state_key = f"ggsel:{seller_id}:listener"
        try:
            data = await self.state.get(self._state_key)
        except Exception as exc:
            logger.warning("GGsel state load failed: %s", exc)
            return False
        self._state_loaded = True
        if not isinstance(data, dict) or data.get("version") != 1:
            return True
        try:
            self._restore_state(data)
        except (TypeError, ValueError) as exc:
            logger.warning("GGsel state is malformed, starting fresh: %s", exc)
            self._reset_state()
        else:
            self._state_dirty = False
        return True

    def _restore_state(self, data: dict[str, Any]) -> None:
        raw_chats = data.get("chats") or {}
        if not isinstance(raw_chats, dict):
            raise ValueError("chats must be an object")
        chats: dict[int, _ChatState] = {}
        for raw_id, row in raw_chats.items():
            if not isinstance(row, dict):
                raise ValueError(f"bad chat state {raw_id!r}")
            chats[int(raw_id)] = _ChatState(
                last_id=int(row.get("last_id") or 0),
                last_at=row.get("last_at"),
                count=None if row.get("count") is None else int(row["count"]),
                pending=bool(row.get("pending", False)),
            )
        self._chats = chats
        self._chats_ready = bool(data.get("chats_ready"))
        self._sales = self._id_list(data.get("sales"), "sales")[: self._sales_limit]
        self._sales_ready = bool(data.get("sales_ready"))
        self._reviews = self._id_list(data.get("reviews"), "reviews")[: self._reviews_limit]
        self._reviews_ready = bool(data.get("reviews_ready"))

    @staticmethod
    def _id_list(raw: Any, field: str) -> list[int]:
        if raw is None:
            return []
        if not isinstance(raw, list):
            raise ValueError(f"{field} must be a list")
        return [int(value) for value in raw]

    def _reset_state(self) -> None:
        self._chats.clear()
        self._chats_ready = False
        self._sales.clear()
        self._sales_ready = False
        self._reviews.clear()
        self._reviews_ready = False
        self._state_dirty = False

    def _snapshot(self) -> dict[str, Any]:
        return {
            "version": 1,
            "chats": {
                str(chat_id): {
                    "last_id": state.last_id,
                    "last_at": state.last_at,
                    "count": state.count,
                    **({"pending": True} if state.pending else {}),
                }
                for chat_id, state in self._chats.items()
            },
            "chats_ready": self._chats_ready,
            "sales": list(self._sales),
            "sales_ready": self._sales_ready,
            "reviews": list(self._reviews),
            "reviews_ready": self._reviews_ready,
        }

    async def _save_state(self) -> None:
        if (
            self.state is None
            or not self._state_loaded
            or not self._state_dirty
            or self._state_key is None
        ):
            return
        async with self._state_lock:
            if not self._state_dirty:
                return
            version = self._state_version
            snapshot = self._snapshot()
            try:
                await self.state.set(self._state_key, snapshot)
            except Exception as exc:
                logger.warning("GGsel state save failed: %s", exc)
                return
            if version == self._state_version:
                self._state_dirty = False
