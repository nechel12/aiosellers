"""Official V2 offers, including asynchronous batch state changes."""

from collections.abc import Mapping, Sequence
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, model_validator

from .categories import Category
from .jobs import JobEnqueued
from .transport import V2Transport
from .types import JsonObject, Page, V2Model, positive_id

Delivery = Literal["auto", "manual"]
OfferStatus = Literal["active", "paused", "draft"]
OfferSort = Literal[
    "price_asc",
    "price_desc",
    "sales_count_asc",
    "sales_count_desc",
    "products_count_asc",
    "products_count_desc",
]


class _RequestModel(BaseModel):
    model_config = ConfigDict(
        strict=True, extra="forbid", hide_input_in_errors=True, revalidate_instances="always"
    )


class PrePaymentInput(_RequestModel):
    is_enabled: bool | None = None
    url: str | None = None
    allow_payment: bool | None = None
    # Documented PATCH example, not listed in the property table.
    is_disabled: bool | None = None

    @model_validator(mode="after")
    def validate_nonnull(self) -> Self:
        for field in ("is_enabled", "allow_payment", "is_disabled"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class NotificationInput(_RequestModel):
    type: Literal["email", "url"] | None = None
    url: str | None = None
    email: str | None = None
    http_method: Literal["GET", "POST"] | None = None
    is_disabled: bool | None = None
    is_default: bool | None = None
    # Documented PATCH example, not listed in the property table.
    is_enabled: bool | None = None

    @model_validator(mode="after")
    def validate_nonnull(self) -> Self:
        for field in ("is_disabled", "is_default", "is_enabled"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class OfferPatch(_RequestModel):
    """Partial update; omitted fields stay omitted, explicit nullable values survive."""

    title_ru: str | None = None
    title_en: str | None = None
    description_ru: str | None = None
    description_en: str | None = None
    instructions_ru: str | None = None
    instructions_en: str | None = None
    cover_image_ru: str | None = Field(default=None, repr=False)
    cover_image_en: str | None = Field(default=None, repr=False)
    price: FiniteFloat | None = None
    currency: str | None = None
    is_autoselling: bool | None = None
    category_id: int | None = None
    min_quantity: int | None = None
    max_quantity: int | None = None
    quantity: int | None = None
    is_unlimited_quantity: bool | None = None
    post_payment_url: str | None = None
    delivery: Delivery | None = None
    pre_payment_settings: PrePaymentInput | None = None
    notification_settings: NotificationInput | None = None

    @model_validator(mode="after")
    def validate_fields(self) -> Self:
        # The PATCH property table repeats create's required flags, but its
        # official examples contain only the fields to change.
        for field in (
            "title_ru",
            "title_en",
            "description_ru",
            "description_en",
            "instructions_ru",
            "instructions_en",
            "cover_image_ru",
            "price",
            "category_id",
        ):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        if self.category_id is not None:
            positive_id(self.category_id)
        if self.quantity is not None and self.quantity < 0:
            raise ValueError("quantity cannot be negative")
        if self.min_quantity is not None and self.max_quantity is not None:
            if self.max_quantity < self.min_quantity:
                raise ValueError("max_quantity must be >= min_quantity")
        return self


class OfferCreate(OfferPatch):
    """Create an offer using documented required fields.

    instructions_ru/en are omitted in every official create example despite
    being labelled required in the property table; allow omission (not null).
    """

    title_ru: str
    title_en: str
    description_ru: str
    description_en: str
    cover_image_ru: str = Field(repr=False)
    price: FiniteFloat
    category_id: int


class PrePaymentSettings(V2Model):
    is_enabled: bool | None = None
    url: str | None = None
    allow_payment: bool | None = None


class NotificationSettings(V2Model):
    type: str | None = None
    url: str | None = None
    email: str | None = None
    http_method: str | None = None
    is_disabled: bool | None = None
    is_default: bool | None = None


class Offer(V2Model):
    """Common offer/list representation; draft and summary fields may be absent."""

    id: int
    status: str | None = None
    title_ru: str | None = None
    title_en: str | None = None
    description_ru: str | None = None
    description_en: str | None = None
    instructions_ru: str | None = None
    instructions_en: str | None = None
    cover_image_ru_url: str | None = None
    cover_image_en_url: str | None = None
    category: Category | None = None
    price: float | None = None
    currency: str | None = None
    quantity: int | None = None
    is_unlimited_quantity: bool | None = None
    min_quantity: int | None = None
    max_quantity: int | None = None
    is_autoselling: bool | None = None
    delivery: str | None = None
    has_options: bool | None = None
    has_products: bool | None = None
    has_splitted_products: bool | None = None
    sold_splitted_products_count: int | None = None
    sold_products_count: int | None = None
    in_stock_products_count: int | None = None
    in_stock_splitted_products_count: int | None = None
    created_at: str | None = None
    updated_at: str | None = None
    post_payment_url: str | None = None
    pre_payment_settings: PrePaymentSettings | None = None
    notification_settings: NotificationSettings | None = None


class _OfferResponse(V2Model):
    data: Offer


def _offer_ids(offer_ids: Sequence[int]) -> list[int]:
    if not isinstance(offer_ids, Sequence) or isinstance(
        offer_ids, (str, bytes, bytearray, memoryview)
    ):
        raise ValueError("offer_ids must be an array of IDs")
    ids = [positive_id(value) for value in offer_ids]
    if not 1 <= len(ids) <= 100:
        raise ValueError("offer_ids must contain between 1 and 100 IDs")
    return ids


class OffersAPI:
    def __init__(self, transport: V2Transport) -> None:
        self._transport = transport

    async def list(
        self,
        *,
        page: int | None = None,
        limit: int | None = None,
        search: str | None = None,
        category_id: int | None = None,
        status: OfferStatus | None = None,
        sort: OfferSort | None = None,
        delivery: Delivery | None = None,
        updated_at_from: str | None = None,
    ) -> Page[Offer]:
        params: dict[str, int | str] = {}
        for key, value in (("page", page), ("limit", limit), ("category_id", category_id)):
            if value is not None:
                params[key] = positive_id(value)
        if status is not None and status not in ("active", "paused", "draft"):
            raise ValueError("invalid offer status filter")
        if sort is not None and sort not in (
            "price_asc",
            "price_desc",
            "sales_count_asc",
            "sales_count_desc",
            "products_count_asc",
            "products_count_desc",
        ):
            raise ValueError("invalid offer sort")
        if delivery is not None and delivery not in ("auto", "manual"):
            raise ValueError("invalid offer delivery filter")
        for key, text_value in (
            ("search", search),
            ("status", status),
            ("sort", sort),
            ("delivery", delivery),
            ("updated_at_from", updated_at_from),
        ):
            if text_value is not None:
                if not isinstance(text_value, str):
                    raise ValueError(f"{key} must be a string")
                params[key] = text_value
        response = await self._transport.request("GET", "offers", params=params)
        return Page[Offer].model_validate(response)

    async def get(self, offer_id: int) -> Offer:
        response = await self._transport.request("GET", f"offers/{positive_id(offer_id)}")
        return _OfferResponse.model_validate(response).data

    async def create(self, offer: OfferCreate | Mapping[str, object]) -> Offer:
        body: JsonObject = OfferCreate.model_validate(offer).model_dump(exclude_unset=True)
        response = await self._transport.request("POST", "offers", json_body=body)
        return _OfferResponse.model_validate(response).data

    async def patch(self, offer_id: int, offer: OfferPatch | Mapping[str, object]) -> Offer:
        body: JsonObject = OfferPatch.model_validate(offer).model_dump(exclude_unset=True)
        response = await self._transport.request(
            "PATCH", f"offers/{positive_id(offer_id)}", json_body=body
        )
        return _OfferResponse.model_validate(response).data

    async def batch_activate(self, offer_ids: Sequence[int]) -> JobEnqueued:
        response = await self._transport.request(
            "POST", "offers/batch_activate", json_body={"offer_ids": _offer_ids(offer_ids)}
        )
        return JobEnqueued.model_validate(response)

    async def batch_pause(self, offer_ids: Sequence[int]) -> JobEnqueued:
        response = await self._transport.request(
            "POST", "offers/batch_pause", json_body={"offer_ids": _offer_ids(offer_ids)}
        )
        return JobEnqueued.model_validate(response)

    async def batch_delete(self, offer_ids: Sequence[int]) -> JobEnqueued:
        response = await self._transport.request(
            "POST", "offers/batch_delete", json_body={"offer_ids": _offer_ids(offer_ids)}
        )
        return JobEnqueued.model_validate(response)
