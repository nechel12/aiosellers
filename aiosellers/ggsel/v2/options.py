"""Seller API V2 options and variants.

Contracts: /docs/v2/list-offer-options-visible-to-seller, view-option,
create-many, batch-update-options-visibility, archive-options,
create-or-update-variants, archive-option-variants-asynchronously,
batch-update-variants-visibility.
"""

from __future__ import annotations

import builtins
from collections.abc import Sequence
from typing import Annotated, ClassVar, Generic, Literal, Self, TypeVar

from pydantic import ConfigDict, Field, FiniteFloat, model_validator

from .jobs import JobEnqueued
from .transport import V2Transport
from .types import JsonObject, Page, V2Model, positive_id

T = TypeVar("T")
OptionType = Literal["text", "multiline_text", "check_box", "radio_button"]
OptionStatus = Literal["active", "archived", "hidden"]
Visibility = Literal["active", "hidden"]
DeleteAll = Literal["true", "false"]
InputId = Annotated[int, Field(strict=True, gt=0)]


class _Model(V2Model):
    # Keep fields introduced by a newer server. Do not invent values for
    # optional properties in the published schemas.
    model_config = ConfigDict(extra="allow", strict=True)


class Variant(_Model):
    id: int
    title_ru: str | None = None
    title_en: str | None = None
    price: float | None = None
    discount_type: str | None = None
    impact_type: str | None = None
    is_default: bool | None = None
    status: str | None = None
    position: int | None = None
    in_stock_products_count: int | None = None
    sold_products_count: int | None = None


class Option(_Model):
    id: int
    status: str | None = None
    type: str | None = None
    title_ru: str | None = None
    title_en: str | None = None
    comment_ru: str | None = None
    comment_en: str | None = None
    is_required: bool | None = None
    is_price_modifier_hidden: bool | None = None
    has_splitted_products: bool | None = None
    position: int | None = None
    variants: list[Variant] | None = None


class _Data(_Model, Generic[T]):
    data: T


class ArchiveOptionsResult(_Model):
    """The archive-options response does not mark its properties required.

    If success and job_id are both absent, archival has not been confirmed.
    A job_id alone does not confirm that an asynchronous job has completed.
    """

    success: bool | None = None
    job_id: str | None = None


ArchiveVariantsResult = JobEnqueued


class _Input(_Model):
    # Unknown response fields are retained, but mutating request payloads must
    # not forward arbitrary or output-only fields to the server. Revalidate
    # reusable model instances too, in case the caller has edited one.
    model_config = ConfigDict(extra="forbid", strict=True, revalidate_instances="always")

    # Optional is not the same as nullable. The request documents mark
    # properties optional; except for documented nullable fields, explicit
    # null is not permitted. Dump only properties the caller actually set.
    _nullable_fields: ClassVar[frozenset[str]] = frozenset()

    @model_validator(mode="after")
    def _check_explicit_null(self) -> Self:
        for name in self.model_fields_set & type(self).model_fields.keys():
            if name not in self._nullable_fields and getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null; omit it instead")
        return self


class OptionInput(_Input):
    """One create/update item, with the documented fields all optional."""

    _nullable_fields: ClassVar[frozenset[str]] = frozenset({"comment_en"})

    id: InputId | None = None
    type: OptionType | None = None
    status: OptionStatus | None = None
    has_splitted_products: bool | None = None
    title_ru: str | None = None
    title_en: str | None = None
    comment_ru: str | None = None
    comment_en: str | None = None
    is_required: bool | None = None
    is_price_modifier_hidden: bool | None = None
    position: int | None = None


class VariantInput(_Input):
    """One create/update variant; omit id to create a record.

    The published request schema uses is_default (and the variants wrapper).
    Some documentation examples instead show default (and options); these
    conflicting example spellings are not sent as alternative wire fields.
    """

    id: InputId | None = None
    title_ru: str | None = None
    title_en: str | None = None
    price: int | FiniteFloat | None = None
    discount_type: Literal["fixed", "percent"] | None = None
    impact_type: Literal["increase", "decrease"] | None = None
    is_default: bool | None = None
    status: OptionStatus | None = None
    position: int | None = None


class VisibilityInput(_Input):
    id: InputId
    status: Visibility


def _options_path(offer_id: int) -> str:
    return f"offers/{positive_id(offer_id)}/options"


def _option_path(offer_id: int, option_id: int) -> str:
    return f"{_options_path(offer_id)}/{positive_id(option_id)}"


def _option_items(items: Sequence[OptionInput | JsonObject]) -> list[JsonObject]:
    return [
        OptionInput.model_validate(item).model_dump(mode="json", exclude_unset=True)
        for item in items
    ]


def _variant_items(items: Sequence[VariantInput | JsonObject]) -> list[JsonObject]:
    return [
        VariantInput.model_validate(item).model_dump(mode="json", exclude_unset=True)
        for item in items
    ]


def _visibility_items(items: Sequence[VisibilityInput | JsonObject]) -> list[JsonObject]:
    return [
        VisibilityInput.model_validate(item).model_dump(mode="json", exclude_unset=True)
        for item in items
    ]


def _archive_body(
    ids_key: str, ids: Sequence[int] | None, delete_all: DeleteAll | None
) -> JsonObject:
    body: JsonObject = {}
    if ids is not None:
        if not isinstance(ids, Sequence) or isinstance(ids, (str, bytes, bytearray, memoryview)):
            raise ValueError(f"{ids_key} must contain integers")
        body[ids_key] = [positive_id(value) for value in ids]
    if delete_all is not None and delete_all not in ("true", "false"):
        raise ValueError("delete_all must be the string 'true' or 'false'")
    if delete_all == "true" and ids:
        raise ValueError("archive all and record IDs are mutually exclusive")
    if delete_all != "true" and not ids:
        raise ValueError("provide record IDs or explicitly set delete_all to 'true'")
    if delete_all is not None:
        body["delete_all"] = delete_all
    return body


class OptionsAPI:
    """Option and variant operations scoped to an existing offer."""

    def __init__(self, transport: V2Transport) -> None:
        self._transport = transport

    async def list(self, offer_id: int) -> Page[Option]:
        """Get seller-visible options. No page query is documented."""
        result = await self._transport.request("GET", _options_path(offer_id))
        return Page[Option].model_validate(result)

    async def get(self, offer_id: int, option_id: int) -> Option:
        result = await self._transport.request("GET", _option_path(offer_id, option_id))
        return _Data[Option].model_validate(result).data

    async def create_many(
        self, offer_id: int, options: Sequence[OptionInput | JsonObject]
    ) -> builtins.list[Option]:
        """Create or update options. Omit an item's id to create it."""
        result = await self._transport.request(
            "POST", _options_path(offer_id), json_body={"options": _option_items(options)}
        )
        return _Data[list[Option]].model_validate(result).data

    async def batch_update_visibility(
        self, offer_id: int, options: Sequence[VisibilityInput | JsonObject]
    ) -> builtins.list[Option]:
        result = await self._transport.request(
            "PATCH",
            f"{_options_path(offer_id)}/batch_visibility",
            json_body={"options": _visibility_items(options)},
        )
        return _Data[list[Option]].model_validate(result).data

    async def archive(
        self,
        offer_id: int,
        *,
        option_ids: Sequence[int] | None = None,
        delete_all: DeleteAll | None = None,
    ) -> ArchiveOptionsResult:
        """Archive options; any returned job ID is not a completion guarantee."""
        result = await self._transport.request(
            "DELETE",
            _options_path(offer_id),
            json_body=_archive_body("option_ids", option_ids, delete_all),
        )
        return ArchiveOptionsResult.model_validate(result)

    async def create_or_update_variants(
        self, offer_id: int, option_id: int, variants: Sequence[VariantInput | JsonObject]
    ) -> builtins.list[Variant]:
        """Create or update variants. A fixed offer price may restrict changes."""
        result = await self._transport.request(
            "POST",
            f"{_option_path(offer_id, option_id)}/variants",
            json_body={"variants": _variant_items(variants)},
        )
        return _Data[list[Variant]].model_validate(result).data

    async def archive_variants(
        self,
        offer_id: int,
        option_id: int,
        *,
        option_variant_ids: Sequence[int] | None = None,
        delete_all: DeleteAll | None = None,
    ) -> ArchiveVariantsResult:
        """Submit an async archive job, not a synchronous success assertion."""
        result = await self._transport.request(
            "DELETE",
            f"{_option_path(offer_id, option_id)}/variants",
            json_body=_archive_body("option_variant_ids", option_variant_ids, delete_all),
        )
        return ArchiveVariantsResult.model_validate(result)

    async def batch_update_variants_visibility(
        self, offer_id: int, option_id: int, variants: Sequence[VisibilityInput | JsonObject]
    ) -> builtins.list[Variant]:
        result = await self._transport.request(
            "PATCH",
            f"{_option_path(offer_id, option_id)}/variants/batch_visibility",
            json_body={"variants": _visibility_items(variants)},
        )
        return _Data[list[Variant]].model_validate(result).data


__all__ = [
    "ArchiveOptionsResult",
    "ArchiveVariantsResult",
    "Option",
    "OptionInput",
    "OptionsAPI",
    "Variant",
    "VariantInput",
    "VisibilityInput",
]
