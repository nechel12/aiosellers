"""Official V2 category listing and search."""

from .transport import V2Transport
from .types import Page, V2Model, positive_id


class Category(V2Model):
    id: int
    title: str | None = None
    content_type: str | None = None
    fee: float | None = None
    payment_fee: float | None = None
    tree: str | None = None
    has_children: bool | None = None


class CategoriesAPI:
    def __init__(self, transport: V2Transport) -> None:
        self._transport = transport

    async def list(
        self,
        *,
        parent_id: int | None = None,
        page: int | None = None,
        limit: int | None = None,
    ) -> Page[Category]:
        params = {
            key: positive_id(value)
            for key, value in (("parent_id", parent_id), ("page", page), ("limit", limit))
            if value is not None
        }
        response = await self._transport.request("GET", "categories", params=params)
        return Page[Category].model_validate(response)

    async def search(
        self, q: str, *, page: int | None = None, limit: int | None = None
    ) -> Page[Category]:
        if not isinstance(q, str):
            raise ValueError("q must be a string")
        params: dict[str, str | int] = {"q": q}
        if page is not None:
            params["page"] = positive_id(page)
        if limit is not None:
            params["limit"] = positive_id(limit)
        response = await self._transport.request("GET", "categories/search", params=params)
        return Page[Category].model_validate(response)
