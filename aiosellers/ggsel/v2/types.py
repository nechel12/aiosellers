"""Common response envelopes for the documented GGsel V2 API."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict

type JsonObject = dict[str, Any]


def positive_id(value: int) -> int:
    """Reject bool, floats and path-like input rather than coercing IDs."""
    if type(value) is not int or value <= 0:
        raise ValueError("ID must be a positive integer")
    return value


class V2Model(BaseModel):
    # The server may introduce fields without a new API version.
    model_config = ConfigDict(extra="allow", hide_input_in_errors=True)


class PageInfo(V2Model):
    page: int
    limit: int
    has_next_page: bool
    has_previous_page: bool
    total_pages: int | None = None
    total_count: int | None = None
    polling_required: bool | None = None


class Page[T](V2Model):
    data: list[T]
    pagination: PageInfo
