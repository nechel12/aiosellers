"""Official V2 products (fulfillment inventory) and splitted products."""

from collections.abc import Mapping, Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .jobs import JobEnqueued
from .transport import V2Transport
from .types import JsonObject, Page, V2Model, positive_id

InventoryStatus = Literal["in_stock", "sold"]
DeleteAll = Literal["true", "false"]


class InventoryProduct(V2Model):
    model_config = ConfigDict(hide_input_in_errors=True, strict=True)

    id: int
    # Fulfillment codes/licenses can be sensitive; avoid putting them in repr.
    value: str = Field(repr=False)
    status: str | None = None
    created_at: str | None = None


class ProductInput(BaseModel):
    model_config = ConfigDict(
        strict=True, extra="forbid", hide_input_in_errors=True, revalidate_instances="always"
    )
    value: str = Field(repr=False)


def _products_body(products: Sequence[ProductInput | Mapping[str, object]]) -> JsonObject:
    if not isinstance(products, Sequence) or isinstance(
        products, (str, bytes, bytearray, memoryview)
    ):
        raise ValueError("products must be a sequence of product objects")
    return {"products": [ProductInput.model_validate(item).model_dump() for item in products]}


def _archive_body(product_ids: Sequence[int] | None, delete_all: DeleteAll | None) -> JsonObject:
    if delete_all is not None and delete_all not in ("true", "false"):
        raise ValueError('delete_all must be the documented string "true" or "false"')
    if product_ids is not None and (
        not isinstance(product_ids, Sequence)
        or isinstance(product_ids, (str, bytes, bytearray, memoryview))
    ):
        raise ValueError("product_ids must be an array of IDs")
    ids = None if product_ids is None else [positive_id(value) for value in product_ids]
    # The docs describe both controls as optional, but the operation is
    # destructive: never submit an ambiguous empty request or mixed targets.
    if delete_all == "true" and ids:
        raise ValueError("archive all and product IDs are mutually exclusive")
    if delete_all != "true" and not ids:
        raise ValueError('provide product_ids or explicitly set delete_all="true"')
    body: JsonObject = {}
    if ids is not None:
        body["product_ids"] = ids
    if delete_all is not None:
        body["delete_all"] = delete_all
    return body


def _filters(
    status: InventoryStatus | None, sort_column: str | None, sort_direction: str | None
) -> dict[str, str]:
    if status is not None and status not in ("in_stock", "sold"):
        raise ValueError("status must be in_stock or sold")
    params = {}
    for key, value in (
        ("status", status),
        ("sort_column", sort_column),
        ("sort_direction", sort_direction),
    ):
        if value is not None:
            if not isinstance(value, str):
                raise ValueError(f"{key} must be a string")
            params[key] = value
    return params


def _products_path(offer_id: int) -> str:
    return f"offers/{positive_id(offer_id)}/products"


def _splitted_path(offer_id: int, variant_id: int) -> str:
    return f"offers/{positive_id(offer_id)}/variants/{positive_id(variant_id)}/splitted_products"


class InventoryAPI:
    def __init__(self, transport: V2Transport) -> None:
        self._transport = transport

    async def list_products(
        self,
        offer_id: int,
        *,
        status: InventoryStatus | None = None,
        sort_column: str | None = None,
        sort_direction: str | None = None,
    ) -> Page[InventoryProduct]:
        """Return the server's page; V2 does not document page/limit inputs here."""
        response = await self._transport.request(
            "GET", _products_path(offer_id), params=_filters(status, sort_column, sort_direction)
        )
        return Page[InventoryProduct].model_validate(response)

    async def create_products(
        self, offer_id: int, products: Sequence[ProductInput | Mapping[str, object]]
    ) -> None:
        await self._transport.request(
            "POST", _products_path(offer_id), json_body=_products_body(products), expected=204
        )

    async def archive_products(
        self,
        offer_id: int,
        *,
        product_ids: Sequence[int] | None = None,
        delete_all: DeleteAll | None = None,
    ) -> JobEnqueued:
        response = await self._transport.request(
            "DELETE", _products_path(offer_id), json_body=_archive_body(product_ids, delete_all)
        )
        return JobEnqueued.model_validate(response)

    async def list_splitted_products(
        self,
        offer_id: int,
        variant_id: int,
        *,
        status: InventoryStatus | None = None,
        sort_column: str | None = None,
        sort_direction: str | None = None,
    ) -> Page[InventoryProduct]:
        """Return the server's page; V2 does not document page/limit inputs here."""
        response = await self._transport.request(
            "GET",
            _splitted_path(offer_id, variant_id),
            params=_filters(status, sort_column, sort_direction),
        )
        return Page[InventoryProduct].model_validate(response)

    async def create_splitted_products(
        self,
        offer_id: int,
        variant_id: int,
        products: Sequence[ProductInput | Mapping[str, object]],
    ) -> None:
        await self._transport.request(
            "POST",
            _splitted_path(offer_id, variant_id),
            json_body=_products_body(products),
            expected=204,
        )

    async def archive_splitted_products(
        self,
        offer_id: int,
        variant_id: int,
        *,
        product_ids: Sequence[int] | None = None,
        delete_all: DeleteAll | None = None,
    ) -> JobEnqueued:
        response = await self._transport.request(
            "DELETE",
            _splitted_path(offer_id, variant_id),
            json_body=_archive_body(product_ids, delete_all),
        )
        return JobEnqueued.model_validate(response)
