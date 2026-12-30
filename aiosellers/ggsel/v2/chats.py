"""GGsel Seller API V2 buyer/system chats and anonymous pre-purchase chats."""

from __future__ import annotations

import base64
import binascii
import builtins
import re
from datetime import datetime
from enum import Enum
from typing import Annotated, Generic, Literal, TypeVar
from uuid import UUID

from pydantic import Field, field_validator, model_validator

from .transport import V2Transport
from .types import JsonObject, V2Model, positive_id

ChatAuthor = Literal["seller", "buyer", "support", "notifications"]
PrePurchaseAuthor = Literal["buyer", "seller"]
ChatStatus = Literal["active", "expired", "stopped_by_seller"]
StopReason = Literal["expired", "stopped_by_seller"]
ResponseId = Annotated[int, Field(strict=True, gt=0)]
NonnegativeInt = Annotated[int, Field(strict=True, ge=0)]


class ChatOffer(V2Model):
    id: ResponseId | None = None
    title: str | None = None


class ChatBuyer(V2Model):
    email: str | None = Field(default=None, repr=False)


class ChatLastMessage(V2Model):
    id: ResponseId
    text: str | None = Field(default=None, repr=False)
    author: ChatAuthor | None = None
    has_image: bool | None = None
    created_at: datetime | None = None


class Chat(V2Model):
    id: ResponseId
    order_id: ResponseId | None = None
    offer: ChatOffer | None = None
    buyer: ChatBuyer | None = None
    is_unread: bool | None = None
    unread_count: NonnegativeInt | None = None
    last_message: ChatLastMessage | None = None
    # Keep raw ISO 8601 text intact; rounding this value can lose updates.
    last_message_at: str | None = None
    created_at: datetime | None = None


class SystemChat(V2Model):
    id: ResponseId
    kind: Literal["support", "notifications"] | None = None
    is_read_only: bool | None = None
    is_unread: bool | None = None
    unread_count: NonnegativeInt | None = None
    last_message: ChatLastMessage | None = None
    last_message_at: str | None = None
    created_at: datetime | None = None


class PrePurchaseOffer(V2Model):
    id: ResponseId | None = None
    title: str | None = None


class PrePurchaseBuyer(V2Model):
    username: str | None = Field(default=None, repr=False)


class PrePurchaseLastMessage(V2Model):
    id: ResponseId
    text: str | None = Field(default=None, repr=False)
    author: PrePurchaseAuthor | None = None
    has_image: bool | None = None
    created_at: datetime | None = None


class PrePurchaseChat(V2Model):
    id: ResponseId
    offer: PrePurchaseOffer | None = None
    buyer: PrePurchaseBuyer | None = None
    status: ChatStatus | None = None
    stop_reason: StopReason | None = None
    is_unread: bool | None = None
    last_message: PrePurchaseLastMessage | None = None
    last_message_at: str | None = None
    created_at: datetime | None = None
    expires_at: datetime | None = None
    stopped_at: datetime | None = None


def _timestamp(value: str | datetime) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    if not isinstance(value, str) or ("T" not in value and " " not in value):
        raise ValueError("last_message_at_from must be an ISO 8601 date-time")
    # Validate without normalizing the original string or losing microseconds.
    try:
        datetime.fromisoformat(value)
    except ValueError:
        raise ValueError("last_message_at_from must be an ISO 8601 date-time") from None
    return value


class ChatCursor(V2Model):
    last_message_at_from: str
    after_id: ResponseId

    @field_validator("last_message_at_from")
    @classmethod
    def _validate_timestamp(cls, value: str) -> str:
        return _timestamp(value)


class ChatListPagination(V2Model):
    limit: NonnegativeInt
    has_next_page: bool
    unread_chats_count: NonnegativeInt
    next_filter: ChatCursor | None

    @model_validator(mode="after")
    def _validate_next_page(self) -> ChatListPagination:
        if self.has_next_page and self.next_filter is None:
            raise ValueError("has_next_page requires a next_filter cursor")
        return self

    def resume_cursor(self, previous: ChatCursor | None = None) -> ChatCursor | None:
        """Do not overwrite the saved polling cursor when a response is empty."""
        return self.next_filter if self.next_filter is not None else previous


C = TypeVar("C", Chat, PrePurchaseChat)


class ChatListPage(V2Model, Generic[C]):
    data: list[C]
    pagination: ChatListPagination


class MessageAttachment(V2Model):
    id: ResponseId
    type: Literal["image"]
    url: str = Field(repr=False)
    expires_at: datetime


class ChatMessage(V2Model):
    id: ResponseId
    text: str | None = Field(repr=False)
    author: ChatAuthor
    is_read: bool | None
    created_at: datetime | None
    attachments: list[MessageAttachment]


class PrePurchaseMessage(V2Model):
    id: ResponseId
    text: str | None = Field(default=None, repr=False)
    author: PrePurchaseAuthor | None = None
    is_read: bool | None = None
    created_at: datetime | None = None
    attachments: list[MessageAttachment] | None = None
    image_placeholder_key: str | None = Field(default=None, repr=False)


class MessagePagination(V2Model):
    limit: NonnegativeInt
    has_older_messages: bool
    has_newer_messages: bool


M = TypeVar("M", ChatMessage, PrePurchaseMessage)


class MessagePage(V2Model, Generic[M]):
    data: list[M]
    pagination: MessagePagination


class ReadResult(V2Model):
    success: bool
    unread_count: NonnegativeInt


class PrePurchaseReadResult(V2Model):
    success: bool
    is_unread: bool


class PrePurchaseStopResult(V2Model):
    success: bool
    status: str


T = TypeVar("T")


class _Data(V2Model, Generic[T]):
    data: T


class _Omitted(Enum):
    VALUE = 0


_OMITTED = _Omitted.VALUE


def _query(
    *,
    limit: int | None = None,
    last_message_at_from: str | datetime | None = None,
    after_id: int | None = None,
    is_unread: bool | None = None,
    offer_ids: str | None = None,
    order_ids: str | None = None,
    buyer_email: str | None = None,
    q: str | None = None,
) -> dict[str, str | int | bool | None]:
    params = _history_params(limit=limit)
    if last_message_at_from is not None:
        params["filter[last_message_at_from]"] = _timestamp(last_message_at_from)
    if after_id is not None:
        if last_message_at_from is None:
            raise ValueError("filter[after_id] requires filter[last_message_at_from]")
        params["filter[after_id]"] = positive_id(after_id)
    if is_unread is not None:
        if not isinstance(is_unread, bool):
            raise ValueError("is_unread must be a boolean")
        params["filter[is_unread]"] = is_unread
    for name, value in (
        ("offer_ids", offer_ids),
        ("order_ids", order_ids),
        ("buyer_email", buyer_email),
        ("q", q),
    ):
        if value is not None:
            if not isinstance(value, str):
                raise ValueError(f"{name} must be a string")
            params[f"filter[{name}]"] = value
    return params


def _history_params(
    *,
    limit: int | None = None,
    before_id: int | None = None,
    after_id: int | None = None,
) -> dict[str, str | int | bool | None]:
    if before_id is not None and after_id is not None:
        raise ValueError("before_id and after_id cannot be combined")
    params: dict[str, str | int | bool | None] = {}
    if limit is not None:
        positive_id(limit)
        if limit > 100:
            raise ValueError("limit must not exceed 100")
        params["limit"] = limit
    if before_id is not None:
        params["before_id"] = positive_id(before_id)
    if after_id is not None:
        params["after_id"] = positive_id(after_id)
    return params


def _headers(
    locale: str | None = None, idempotency_key: str | None = None
) -> dict[str, str] | None:
    result: dict[str, str] = {}
    if locale is not None:
        if (
            not isinstance(locale, str)
            or not locale
            or any(ord(ch) < 33 or ord(ch) > 126 for ch in locale)
        ):
            raise ValueError("locale must be a non-empty visible ASCII string")
        result["locale"] = locale
    if idempotency_key is not None:
        if not isinstance(idempotency_key, str) or not re.fullmatch(
            r"[!-~]{1,64}", idempotency_key
        ):
            raise ValueError("idempotency_key must contain 1–64 visible ASCII characters")
        result["Idempotency-Key"] = idempotency_key
    return result or None


def _message_body(text: str | None, image: str | None, *, buyer_chat: bool) -> JsonObject:
    body: JsonObject = {}
    if text is not None:
        if not isinstance(text, str):
            raise ValueError("text must be a string")
        if buyer_chat and len(text) > 4000:
            raise ValueError("text must not exceed 4000 characters")
        # A text of only whitespace is empty under the buyer-chat contract.
        if text.strip():
            body["text"] = text
    if image is not None:
        if not isinstance(image, str):
            raise ValueError("image must be an image data URI")
        matches = re.fullmatch(r"data:(image/[A-Za-z0-9.+-]+);base64,([A-Za-z0-9+/=]*)", image)
        if matches is None:
            raise ValueError("image must be a base64 image data URI")
        if buyer_chat and matches.group(1).lower() not in ("image/jpeg", "image/png", "image/webp"):
            raise ValueError("image must be JPEG, PNG or WebP")
        encoded = matches.group(2)
        if buyer_chat and len(encoded) > ((5 * 1024 * 1024 + 2) // 3) * 4:
            raise ValueError("image exceeds 5 MiB")
        try:
            content = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error):
            raise ValueError("image contains invalid base64") from None
        if not content:
            raise ValueError("image must not be empty")
        if buyer_chat and len(content) > 5 * 1024 * 1024:
            raise ValueError("image exceeds 5 MiB")
        # Actual image decoding and dimensions are validated by the server.
        body["image"] = image
    if not body:
        raise ValueError("send_message requires non-empty text or image")
    return body


def _input_id(value: str | UUID) -> str:
    if not isinstance(value, (str, UUID)):
        raise ValueError("input_id must be a UUIDv4")
    try:
        parsed = UUID(value) if isinstance(value, str) else value
    except ValueError:
        raise ValueError("input_id must be a UUIDv4") from None
    if parsed.version != 4:
        raise ValueError("input_id must be a UUIDv4")
    return str(parsed)


class ChatsAPI:
    """Buyer and system chat operations (V2, separate from the V1 event listener)."""

    def __init__(self, transport: V2Transport) -> None:
        self._transport = transport

    async def list(
        self,
        *,
        limit: int | None = None,
        last_message_at_from: str | datetime | None = None,
        after_id: int | None = None,
        is_unread: bool | None = None,
        offer_ids: str | None = None,
        order_ids: str | None = None,
        buyer_email: str | None = None,
        locale: str | None = None,
    ) -> ChatListPage[Chat]:
        """Get one page; pass both next_filter fields and repeat other filters.

        Without last_message_at_from the server returns only the latest chats.
        To traverse all chats, begin at 1970-01-01T00:00:00Z. For polling, retain
        the saved cursor on empty pages. The docs recommend a five-second
        overlap without after_id and deduplication by (chat.id, last_message.id).
        """
        raw = await self._transport.request(
            "GET",
            "chats",
            params=_query(
                limit=limit,
                last_message_at_from=last_message_at_from,
                after_id=after_id,
                is_unread=is_unread,
                offer_ids=offer_ids,
                order_ids=order_ids,
                buyer_email=buyer_email,
            ),
            headers=_headers(locale),
        )
        return ChatListPage[Chat].model_validate(raw)

    async def list_system(self, *, locale: str | None = None) -> builtins.list[SystemChat]:
        raw = await self._transport.request("GET", "chats/system", headers=_headers(locale))
        return _Data[builtins.list[SystemChat]].model_validate(raw).data

    async def list_messages(
        self,
        chat_id: int,
        *,
        limit: int | None = None,
        before_id: int | None = None,
        after_id: int | None = None,
    ) -> MessagePage[ChatMessage]:
        """Read a history page without changing unread state."""
        raw = await self._transport.request(
            "GET",
            f"chats/{positive_id(chat_id)}/messages",
            params=_history_params(limit=limit, before_id=before_id, after_id=after_id),
        )
        return MessagePage[ChatMessage].model_validate(raw)

    async def send_message(
        self,
        chat_id: int,
        *,
        text: str | None = None,
        image: str | None = None,
        idempotency_key: str | None = None,
        locale: str | None = None,
    ) -> ChatMessage:
        """Send once; reuse the same caller-generated key for explicit retries only.

        Image inputs are base64 data URI strings. The server validates image file
        contents and supported dimensions. A new message needs a new key.
        """
        raw = await self._transport.request(
            "POST",
            f"chats/{positive_id(chat_id)}/messages",
            json_body=_message_body(text, image, buyer_chat=True),
            headers=_headers(locale, idempotency_key),
            expected=201,
        )
        return _Data[ChatMessage].model_validate(raw).data

    async def mark_as_read(
        self,
        chat_id: int,
        *,
        last_message_id: int | None | _Omitted = _OMITTED,
    ) -> ReadResult:
        body: JsonObject | None = None
        if last_message_id is not _OMITTED:
            body = {
                "last_message_id": (
                    None if last_message_id is None else positive_id(last_message_id)
                )
            }
        raw = await self._transport.request(
            "POST", f"chats/{positive_id(chat_id)}/read", json_body=body
        )
        return _Data[ReadResult].model_validate(raw).data


class PrePurchaseChatsAPI:
    """Anonymous buyer chats started before an order is purchased."""

    def __init__(self, transport: V2Transport) -> None:
        self._transport = transport

    async def list(
        self,
        *,
        limit: int | None = None,
        last_message_at_from: str | datetime | None = None,
        after_id: int | None = None,
        is_unread: bool | None = None,
        offer_ids: str | None = None,
        buyer_email: str | None = None,
        q: str | None = None,
    ) -> ChatListPage[PrePurchaseChat]:
        raw = await self._transport.request(
            "GET",
            "anonymous_chats",
            params=_query(
                limit=limit,
                last_message_at_from=last_message_at_from,
                after_id=after_id,
                is_unread=is_unread,
                offer_ids=offer_ids,
                buyer_email=buyer_email,
                q=q,
            ),
        )
        return ChatListPage[PrePurchaseChat].model_validate(raw)

    async def get(self, chat_id: int) -> PrePurchaseChat:
        raw = await self._transport.request("GET", f"anonymous_chats/{positive_id(chat_id)}")
        return _Data[PrePurchaseChat].model_validate(raw).data

    async def list_messages(
        self,
        chat_id: int,
        *,
        limit: int | None = None,
        before_id: int | None = None,
        after_id: int | None = None,
    ) -> MessagePage[PrePurchaseMessage]:
        raw = await self._transport.request(
            "GET",
            f"anonymous_chats/{positive_id(chat_id)}/messages",
            params=_history_params(limit=limit, before_id=before_id, after_id=after_id),
        )
        return MessagePage[PrePurchaseMessage].model_validate(raw)

    async def send_message(
        self,
        chat_id: int,
        *,
        input_id: str | UUID,
        text: str | None = None,
        image: str | None = None,
    ) -> PrePurchaseMessage:
        """Send once. A UUIDv4 input_id identifies the message for explicit replay."""
        body = _message_body(text, image, buyer_chat=False)
        body["input_id"] = _input_id(input_id)
        raw = await self._transport.request(
            "POST",
            f"anonymous_chats/{positive_id(chat_id)}/messages",
            json_body=body,
            expected=(200, 201),
        )
        return _Data[PrePurchaseMessage].model_validate(raw).data

    async def mark_as_read(self, chat_id: int, *, last_message_id: int) -> PrePurchaseReadResult:
        raw = await self._transport.request(
            "POST",
            f"anonymous_chats/{positive_id(chat_id)}/read",
            json_body={"last_message_id": positive_id(last_message_id)},
        )
        return _Data[PrePurchaseReadResult].model_validate(raw).data

    async def stop(self, chat_id: int) -> PrePurchaseStopResult:
        raw = await self._transport.request("POST", f"anonymous_chats/{positive_id(chat_id)}/stop")
        return _Data[PrePurchaseStopResult].model_validate(raw).data
