"""GGsel Seller API V2 advertising: bids, cost estimates and templates."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import date as Date
from typing import Annotated, Any, Generic, Literal, TypeVar

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    TypeAdapter,
    field_validator,
    model_validator,
)

from .transport import V2Transport
from .types import JsonObject, Page, PageInfo

T = TypeVar("T")
PositiveId = Annotated[StrictInt, Field(gt=0)]
FiniteNumber = Annotated[float, Field(strict=True, allow_inf_nan=False)]


class _Response(BaseModel):
    # Retain fields introduced by the server, including per-operation diagnostics.
    model_config = ConfigDict(
        extra="allow", revalidate_instances="always", hide_input_in_errors=True
    )


class _Input(BaseModel):
    model_config = ConfigDict(
        extra="forbid", revalidate_instances="always", hide_input_in_errors=True
    )


class _Data(_Response, Generic[T]):
    data: T


class SuccessResponse(_Response):
    success: Literal[True]

    @field_validator("success", mode="before")
    @classmethod
    def _true_boolean(cls, value: Any) -> Any:
        if value is not True:
            raise ValueError("success must be true")
        return value


class BidPeriod(_Input):
    date_from: Date
    date_to: Date

    @field_validator("date_from", "date_to", mode="before")
    @classmethod
    def _validate_date(cls, value: Any) -> Date:
        return _date(value)

    @model_validator(mode="after")
    def _check_order(self) -> BidPeriod:
        if self.date_to < self.date_from:
            raise ValueError("date_to must not precede date_from")
        return self


class AdvertisingTemplateItem(_Response):
    offer_id: PositiveId
    bid: FiniteNumber


class AdvertisingTemplate(_Response):
    id: int
    name: str
    status: str
    items_count: int


class AdvertisingTemplateDetail(AdvertisingTemplate):
    items: list[AdvertisingTemplateItem]


class AdvertisingTemplateListItem(_Response):
    offer_id: int
    offer_title: str
    offer_status: str
    bid: Annotated[str, Field(pattern=r"^\d+\.\d{2}$")]
    kind: str


class AdvertisingSeller(_Response):
    id: int
    name: str


class AdvertisingBid(_Response):
    offer_id: int
    sum: float
    date: Date
    is_own: bool
    seller: AdvertisingSeller


class AdvertisingBidPagination(PageInfo):
    total_pages: int
    total_count: int | None
    polling_required: bool


class AdvertisingBidPage(Page[AdvertisingBid]):
    pagination: AdvertisingBidPagination


class AdvertisingBidCost(_Response):
    currency: str
    daily_total: str
    period_total: str
    days: int


class AdvertisingSkippedOffer(_Response):
    offer_id: int
    code: str
    message: str


class AdvertisingOfferError(_Response):
    offer_id: int
    message: str


class AdvertisingAddedOffers(_Response):
    added_offer_ids: list[int]
    skipped: list[AdvertisingSkippedOffer]


class AdvertisingUpdatedBids(_Response):
    updated_offer_ids: list[int]
    errors_by_offer: list[AdvertisingOfferError]


class AdvertisingRemovedOffers(_Response):
    removed_offer_ids: list[int]


class AdvertisingCalculationItem(_Input):
    offer_id: PositiveId


class AdvertisingProductsSource(_Input):
    type: Literal["products"]
    items: list[AdvertisingCalculationItem]


class AdvertisingTemplateSource(_Input):
    type: Literal["template_summpay"]
    template_summpay_id: PositiveId


AdvertisingCalculationSource = AdvertisingProductsSource | AdvertisingTemplateSource


def _date(value: Date | str) -> Date:
    if type(value) is Date:
        return value
    if isinstance(value, str):
        result = Date.fromisoformat(value)
        if result.isoformat() == value:
            return result
    raise ValueError("date must have YYYY-MM-DD format")


def _positive_id(value: int, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _ids(values: Sequence[int], name: str, *, minimum: int, maximum: int) -> list[int]:
    if not isinstance(values, Sequence) or isinstance(
        values, (Mapping, str, bytes, bytearray, memoryview)
    ):
        raise ValueError(f"{name} must be a sequence of integer identifiers")
    if not minimum <= len(values) <= maximum:
        raise ValueError(f"{name} must contain between {minimum} and {maximum} identifiers")
    return [_positive_id(value, name) for value in values]


def _money(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number")
    return value


def _period(period: BidPeriod | Mapping[str, Any]) -> JsonObject:
    return BidPeriod.model_validate(period).model_dump(mode="json")


def _template_items(
    items: Sequence[AdvertisingTemplateItem | Mapping[str, Any]],
) -> list[JsonObject]:
    if not 1 <= len(items) <= 500:
        raise ValueError("items must contain between 1 and 500 entries")
    # Serialize only the documented writable fields; forward-compatible response
    # extras from a template detail must not be sent back as mutation parameters.
    return [
        AdvertisingTemplateItem.model_validate(item).model_dump(include={"offer_id", "bid"})
        for item in items
    ]


def _query(**values: str | int | None) -> dict[str, str | int]:
    return {name: value for name, value in values.items() if value is not None}


def _page_query(page: int | None, limit: int | None) -> dict[str, str | int]:
    if page is not None:
        _positive_id(page, "page")
    if limit is not None:
        _positive_id(limit, "limit")
    return _query(page=page, limit=limit)


def _template_path(template_id: int) -> str:
    return f"advertising/templates/{_positive_id(template_id, 'template_id')}"


class AdvertisingAPI:
    """Explicit advertising operations. No method is called implicitly.

    Creating bids can commit advertising spend. Calculate costs separately,
    review them, and call create_bids only when the intended spend is authorized.
    """

    def __init__(self, transport: V2Transport) -> None:
        self._transport = transport

    async def list_bids(
        self,
        *,
        date: Date | str | None = None,
        category_id: int | None = None,
        page: int | None = None,
        limit: int | None = None,
    ) -> AdvertisingBidPage:
        params = _page_query(page, limit)
        if date is not None:
            params["date"] = _date(date).isoformat()
        if category_id is not None:
            params["category_id"] = _positive_id(category_id, "category_id")
        response = await self._transport.request("GET", "advertising/bids", params=params)
        return AdvertisingBidPage.model_validate(response)

    async def create_bids(
        self,
        *,
        period: BidPeriod | Mapping[str, Any],
        offer_ids: Sequence[int] | None = None,
        sum: float | None = None,
        template_id: int | None = None,
    ) -> SuccessResponse:
        """Create paid advertising bids, using selected offers OR a template."""
        body: JsonObject = {"period": _period(period)}
        if template_id is not None:
            if offer_ids is not None or sum is not None:
                raise ValueError("template_id cannot be combined with offer_ids or sum")
            body["template_id"] = _positive_id(template_id, "template_id")
        else:
            if offer_ids is None or sum is None:
                raise ValueError("provide template_id or offer_ids with sum")
            ids = _ids(offer_ids, "offer_ids", minimum=1, maximum=250)
            # This operation commits advertising spend; reject ambiguous
            # duplicate targets rather than assume the server deduplicates.
            if len(set(ids)) != len(ids):
                raise ValueError("offer_ids must not contain duplicates when creating paid bids")
            body["offer_ids"] = ids
            body["sum"] = _money(sum, "sum")
        response = await self._transport.request(
            "POST", "advertising/bids", json_body=body, expected=201
        )
        return SuccessResponse.model_validate(response)

    async def calculate_bid_costs(
        self,
        *,
        source: AdvertisingCalculationSource | Mapping[str, Any],
        period: BidPeriod | Mapping[str, Any],
        daily_total: float,
    ) -> AdvertisingBidCost:
        """Estimate costs without creating a bid; daily_total is required even for templates."""
        body = {
            "source": TypeAdapter(AdvertisingCalculationSource)
            .validate_python(source)
            .model_dump(mode="json"),
            "period": _period(period),
            "daily_total": _money(daily_total, "daily_total"),
        }
        response = await self._transport.request(
            "POST", "advertising/bid_cost_calculations", json_body=body
        )
        return _Data[AdvertisingBidCost].model_validate(response).data

    async def list_templates(
        self, *, page: int | None = None, limit: int | None = None
    ) -> Page[AdvertisingTemplate]:
        response = await self._transport.request(
            "GET", "advertising/templates", params=_page_query(page, limit)
        )
        return Page[AdvertisingTemplate].model_validate(response)

    async def create_template(
        self,
        *,
        name: str,
        items: Sequence[AdvertisingTemplateItem | Mapping[str, Any]],
    ) -> AdvertisingTemplate:
        response = await self._transport.request(
            "POST",
            "advertising/templates",
            json_body={
                "name": TypeAdapter(str).validate_python(name, strict=True),
                "items": _template_items(items),
            },
            expected=201,
        )
        return _Data[AdvertisingTemplate].model_validate(response).data

    async def get_template(self, template_id: int) -> AdvertisingTemplateDetail:
        response = await self._transport.request("GET", _template_path(template_id))
        return _Data[AdvertisingTemplateDetail].model_validate(response).data

    async def rename_template(self, template_id: int, *, name: str) -> AdvertisingTemplate:
        response = await self._transport.request(
            "PATCH",
            _template_path(template_id),
            json_body={"name": TypeAdapter(str).validate_python(name, strict=True)},
        )
        return _Data[AdvertisingTemplate].model_validate(response).data

    async def delete_templates(self, ids: Sequence[int]) -> SuccessResponse:
        response = await self._transport.request(
            "DELETE",
            "advertising/templates",
            json_body={"ids": _ids(ids, "ids", minimum=1, maximum=500)},
        )
        return SuccessResponse.model_validate(response)

    async def list_template_items(
        self,
        template_id: int,
        *,
        page: int | None = None,
        limit: int | None = None,
        kind: Literal["saved"] | None = None,
    ) -> Page[AdvertisingTemplateListItem]:
        params = _page_query(page, limit)
        if kind is not None:
            if kind != "saved":
                raise ValueError("kind must be 'saved'")
            params["kind"] = kind
        response = await self._transport.request(
            "GET", f"{_template_path(template_id)}/items", params=params
        )
        return Page[AdvertisingTemplateListItem].model_validate(response)

    async def add_offers(
        self, template_id: int, offer_ids: Sequence[int]
    ) -> AdvertisingAddedOffers:
        response = await self._transport.request(
            "POST",
            f"{_template_path(template_id)}/items",
            json_body={"offer_ids": _ids(offer_ids, "offer_ids", minimum=1, maximum=500)},
        )
        return _Data[AdvertisingAddedOffers].model_validate(response).data

    async def update_bids(
        self, template_id: int, items: Sequence[AdvertisingTemplateItem | Mapping[str, Any]]
    ) -> AdvertisingUpdatedBids:
        response = await self._transport.request(
            "PUT",
            f"{_template_path(template_id)}/items",
            json_body={"items": _template_items(items)},
        )
        return _Data[AdvertisingUpdatedBids].model_validate(response).data

    async def remove_offers(
        self, template_id: int, offer_ids: Sequence[int]
    ) -> AdvertisingRemovedOffers:
        response = await self._transport.request(
            "DELETE",
            f"{_template_path(template_id)}/items",
            json_body={"offer_ids": _ids(offer_ids, "offer_ids", minimum=1, maximum=500)},
        )
        return _Data[AdvertisingRemovedOffers].model_validate(response).data


__all__ = [
    "AdvertisingAPI",
    "AdvertisingAddedOffers",
    "AdvertisingBid",
    "AdvertisingBidCost",
    "AdvertisingBidPage",
    "AdvertisingBidPagination",
    "AdvertisingCalculationItem",
    "AdvertisingCalculationSource",
    "AdvertisingOfferError",
    "AdvertisingProductsSource",
    "AdvertisingRemovedOffers",
    "AdvertisingSeller",
    "AdvertisingSkippedOffer",
    "AdvertisingTemplate",
    "AdvertisingTemplateDetail",
    "AdvertisingTemplateItem",
    "AdvertisingTemplateListItem",
    "AdvertisingTemplateSource",
    "AdvertisingUpdatedBids",
    "BidPeriod",
    "SuccessResponse",
]
