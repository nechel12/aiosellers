"""Offline conformance to the twelve GGsel V2 Advertising operation schemas."""

from __future__ import annotations

import asyncio
from datetime import date
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from aiosellers.ggsel.v2.advertising import AdvertisingAPI

PERIOD = {"date_from": "2026-10-01", "date_to": "2026-10-07"}
ITEMS = [{"offer_id": 11, "bid": 0.4}, {"offer_id": 12, "bid": 0.7}]
TEMPLATE = {"id": 21, "name": "Autumn", "status": "active", "items_count": 2}
PAGE = {
    "page": 2,
    "limit": 100,
    "has_next_page": False,
    "has_previous_page": True,
    "total_pages": 2,
    "total_count": None,
}
BID = {
    "offer_id": 11,
    "sum": 0.4,
    "date": "2026-10-01",
    "is_own": False,
    "seller": {"id": 31, "name": "Seller"},
}
COST = {"currency": "USD", "daily_total": "0.8", "period_total": "2.4", "days": 3}
SAVED_ITEM = {
    "offer_id": 11,
    "offer_title": "Title",
    "offer_status": "active",
    "bid": "0.40",
    "kind": "saved",
}
ADDED = {
    "added_offer_ids": [11],
    "skipped": [{"offer_id": 12, "code": "TEST", "message": "Skipped"}],
}
UPDATED = {
    "updated_offer_ids": [11],
    "errors_by_offer": [{"offer_id": 12, "message": "Rejected"}],
}
REMOVED = {"removed_offer_ids": [12]}


def api_for(response):
    transport = AsyncMock()
    transport.request.return_value = response
    return AdvertisingAPI(transport), transport


@pytest.mark.parametrize(
    ("name", "args", "kwargs", "method", "path", "request_kwargs", "response"),
    [
        (
            "list_bids",
            (),
            {"date": date(2026, 10, 1), "category_id": 4, "page": 2, "limit": 100},
            "GET",
            "advertising/bids",
            {"params": {"date": "2026-10-01", "category_id": 4, "page": 2, "limit": 100}},
            {"data": [BID], "pagination": {**PAGE, "polling_required": True}},
        ),
        (
            "create_bids",
            (),
            {"offer_ids": [11, 12], "sum": 0.4, "period": PERIOD},
            "POST",
            "advertising/bids",
            {"json_body": {"offer_ids": [11, 12], "sum": 0.4, "period": PERIOD}, "expected": 201},
            {"success": True},
        ),
        (
            "create_bids",
            (),
            {"template_id": 21, "period": PERIOD},
            "POST",
            "advertising/bids",
            {"json_body": {"template_id": 21, "period": PERIOD}, "expected": 201},
            {"success": True},
        ),
        (
            "calculate_bid_costs",
            (),
            {
                "source": {"type": "products", "items": [{"offer_id": 11}]},
                "period": PERIOD,
                "daily_total": 0.4,
            },
            "POST",
            "advertising/bid_cost_calculations",
            {
                "json_body": {
                    "source": {"type": "products", "items": [{"offer_id": 11}]},
                    "period": PERIOD,
                    "daily_total": 0.4,
                }
            },
            {"data": COST},
        ),
        (
            "calculate_bid_costs",
            (),
            {
                "source": {"type": "template_summpay", "template_summpay_id": 21},
                "period": PERIOD,
                "daily_total": 0,
            },
            "POST",
            "advertising/bid_cost_calculations",
            {
                "json_body": {
                    "source": {"type": "template_summpay", "template_summpay_id": 21},
                    "period": PERIOD,
                    "daily_total": 0,
                }
            },
            {"data": COST},
        ),
        (
            "list_templates",
            (),
            {"page": 2, "limit": 100},
            "GET",
            "advertising/templates",
            {"params": {"page": 2, "limit": 100}},
            {"data": [TEMPLATE], "pagination": PAGE},
        ),
        (
            "create_template",
            (),
            {"name": "Autumn", "items": ITEMS},
            "POST",
            "advertising/templates",
            {"json_body": {"name": "Autumn", "items": ITEMS}, "expected": 201},
            {"data": TEMPLATE},
        ),
        (
            "get_template",
            (21,),
            {},
            "GET",
            "advertising/templates/21",
            {},
            {"data": {**TEMPLATE, "items": ITEMS}},
        ),
        (
            "rename_template",
            (21,),
            {"name": "Autumn"},
            "PATCH",
            "advertising/templates/21",
            {"json_body": {"name": "Autumn"}},
            {"data": TEMPLATE},
        ),
        (
            "delete_templates",
            ([21],),
            {},
            "DELETE",
            "advertising/templates",
            {"json_body": {"ids": [21]}},
            {"success": True},
        ),
        (
            "list_template_items",
            (21,),
            {"kind": "saved", "page": 2, "limit": 100},
            "GET",
            "advertising/templates/21/items",
            {"params": {"kind": "saved", "page": 2, "limit": 100}},
            {"data": [SAVED_ITEM], "pagination": PAGE},
        ),
        (
            "add_offers",
            (21, [11, 12]),
            {},
            "POST",
            "advertising/templates/21/items",
            {"json_body": {"offer_ids": [11, 12]}},
            {"data": ADDED},
        ),
        (
            "update_bids",
            (21, ITEMS),
            {},
            "PUT",
            "advertising/templates/21/items",
            {"json_body": {"items": ITEMS}},
            {"data": UPDATED},
        ),
        (
            "remove_offers",
            (21, [12]),
            {},
            "DELETE",
            "advertising/templates/21/items",
            {"json_body": {"offer_ids": [12]}},
            {"data": REMOVED},
        ),
    ],
)
def test_advertising_official_method_path_body_and_response(
    name, args, kwargs, method, path, request_kwargs, response
):
    api, transport = api_for(response)
    result = asyncio.run(getattr(api, name)(*args, **kwargs))
    transport.request.assert_awaited_once_with(method, path, **request_kwargs)
    actual = result.model_dump(mode="json", exclude_unset=True)
    expected = response if "pagination" in response or "success" in response else response["data"]
    assert actual == expected


@pytest.mark.parametrize(
    ("name", "args", "kwargs"),
    [
        ("get_template", (0,), {}),
        ("rename_template", (True,), {"name": "x"}),
        ("add_offers", (21, []), {}),
        ("add_offers", (21, [1] * 501), {}),
        ("add_offers", (21, {11: 0.1, 12: 0.2}), {}),
        ("add_offers", (21, {11, 12}), {}),
        ("remove_offers", (21, b"12"), {}),
        ("remove_offers", (21, bytearray(b"12")), {}),
        ("delete_templates", ("12",), {}),
        ("delete_templates", (memoryview(b"12"),), {}),
        ("remove_offers", (21, [False]), {}),
        ("delete_templates", ([0],), {}),
        ("delete_templates", ([1] * 501,), {}),
        ("update_bids", (21, [{"offer_id": 1, "bid": float("inf")}]), {}),
        ("create_template", (), {"name": "x", "items": []}),
        ("create_template", (), {"name": "x", "items": ITEMS * 251}),
        ("create_template", (), {"name": "x", "items": [{"offer_id": True, "bid": 0.4}]}),
        ("create_bids", (), {"offer_ids": [11], "template_id": 21, "sum": 1, "period": PERIOD}),
        ("create_bids", (), {"offer_ids": [11], "period": PERIOD}),
        ("create_bids", (), {"offer_ids": [1] * 251, "sum": 1, "period": PERIOD}),
        ("create_bids", (), {"offer_ids": [11, 11], "sum": 1, "period": PERIOD}),
        ("create_bids", (), {"offer_ids": {11: 0.1, 12: 0.2}, "sum": 1, "period": PERIOD}),
        ("create_bids", (), {"template_id": 21, "sum": 1, "period": PERIOD}),
        (
            "create_bids",
            (),
            {"template_id": 21, "period": {"date_from": "2026-10-07", "date_to": "2026-10-01"}},
        ),
        (
            "calculate_bid_costs",
            (),
            {
                "source": {"type": "products", "items": [{"offer_id": 0}]},
                "period": PERIOD,
                "daily_total": 0.4,
            },
        ),
        (
            "calculate_bid_costs",
            (),
            {
                "source": {"type": "template_summpay", "template_summpay_id": 21},
                "period": PERIOD,
                "daily_total": True,
            },
        ),
        ("list_template_items", (21,), {"kind": "invalid"}),
        ("list_bids", (), {"category_id": True}),
        ("list_templates", (), {"page": 0}),
    ],
)
def test_advertising_rejects_bad_input_without_requests(name, args, kwargs):
    api, transport = api_for(None)
    with pytest.raises((ValueError, ValidationError)):
        asyncio.run(getattr(api, name)(*args, **kwargs))
    transport.request.assert_not_awaited()


def test_advertising_no_default_spend_or_query_parameters():
    api, transport = api_for({"data": [], "pagination": PAGE})
    asyncio.run(api.list_templates())
    transport.request.assert_awaited_once_with("GET", "advertising/templates", params={})
    transport.request.reset_mock()
    with pytest.raises(TypeError):
        asyncio.run(api.create_bids())
    transport.request.assert_not_awaited()


def test_advertising_preserves_partial_success_and_unknown_diagnostics():
    data = {"data": {**ADDED, "warnings": ["partial"]}}
    api, transport = api_for(data)
    result = asyncio.run(api.add_offers(21, [11, 12]))
    assert result.added_offer_ids == [11]
    assert result.skipped[0].offer_id == 12
    assert result.skipped[0].code == "TEST"
    assert result.model_extra == {"warnings": ["partial"]}
    transport.request.assert_awaited_once()


@pytest.mark.parametrize("response", [{"success": False}, {"success": 1}, {}, None])
def test_advertising_invalid_success_is_not_silently_accepted(response):
    api, _ = api_for(response)
    with pytest.raises(ValidationError):
        asyncio.run(api.delete_templates([21]))


def test_advertising_bids_requires_polling_flag():
    api, _ = api_for({"data": [], "pagination": PAGE})
    with pytest.raises(ValidationError):
        asyncio.run(api.list_bids())


def test_advertising_dates_and_names_are_validated_without_request():
    api, transport = api_for(None)
    with pytest.raises(ValueError):
        asyncio.run(api.list_bids(date="20261001"))
    with pytest.raises(ValueError):
        asyncio.run(api.create_template(name=3, items=ITEMS))
    transport.request.assert_not_awaited()


def test_advertising_boundary_maximum_is_accepted():
    api, transport = api_for({"data": {"added_offer_ids": [], "skipped": []}})
    asyncio.run(api.add_offers(21, list(range(1, 501))))
    transport.request.assert_awaited_once()


def test_advertising_duplicate_guard_is_specific_to_paid_bid_creation():
    api, transport = api_for({"data": {"added_offer_ids": [11], "skipped": []}})
    asyncio.run(api.add_offers(21, [11, 11]))
    transport.request.assert_awaited_once_with(
        "POST", "advertising/templates/21/items", json_body={"offer_ids": [11, 11]}
    )
