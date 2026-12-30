"""Official V2 contracts for offers, products, categories and async jobs.

MockTransport is the only HTTP implementation used; no seller account required.
"""

import inspect
import json
import unittest
from collections import deque

import httpx
from pydantic import ValidationError

from aiosellers.ggsel.v2.categories import CategoriesAPI, Category
from aiosellers.ggsel.v2.config import GGselV2Config
from aiosellers.ggsel.v2.exceptions import V2ResponseError
from aiosellers.ggsel.v2.inventory import InventoryAPI, ProductInput
from aiosellers.ggsel.v2.jobs import JobEnqueued, JobsAPI
from aiosellers.ggsel.v2.offers import OfferCreate, OfferPatch, OffersAPI
from aiosellers.ggsel.v2.transport import V2Transport


def _page(*rows):
    return {
        "data": list(rows),
        "pagination": {
            "page": 2,
            "limit": 10,
            "has_next_page": True,
            "has_previous_page": True,
            "total_count": None,
        },
    }


def _offer(offer_id=7):
    return {
        "data": {
            "id": offer_id,
            "status": "future_status",
            "title_ru": "test",
            "category": {"id": 8, "title": "category"},
            "future": {"x": 1},
        }
    }


def _create_body():
    return {
        "title_ru": "Товар",
        "title_en": "Offer",
        "description_ru": "Описание",
        "description_en": "Description",
        "cover_image_ru": "data:image/png;base64,AAAA",
        "price": 1.25,
        "category_id": 8,
    }


_JOB = {"success": True, "job_id": "job-123", "queue": "future-field"}
_PRODUCT = {
    "id": 4,
    "value": "synthetic-test-code",
    "status": "available_in_future",
    "created_at": "2026-01-01T00:00:00Z",
}
_CATEGORY = {
    "id": 8,
    "title": "category",
    "content_type": "future",
    "fee": 0.1,
    "payment_fee": 0.02,
    "tree": "Root / Child",
    "has_children": False,
    "future": "retained",
}


class V2OfferContractTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.expected = deque()
        self.calls = []
        self.transport = V2Transport(
            GGselV2Config(api_key="synthetic-test-key", base_url="https://test.invalid/"),
            transport=httpx.MockTransport(self.handle),
        )
        self.offers = OffersAPI(self.transport)
        self.inventory = InventoryAPI(self.transport)
        self.categories = CategoriesAPI(self.transport)
        self.jobs = JobsAPI(self.transport)

    async def asyncTearDown(self):
        await self.transport.close()
        self.assertEqual(len(self.expected), 0)

    def expect(self, method, path, *, params=None, body=None, response=None, status=200):
        self.expected.append((method, path, params or {}, body, response, status))

    def handle(self, request: httpx.Request):
        self.calls.append((request.method, request.url.path))
        method, path, params, body, response, status = self.expected.popleft()
        self.assertEqual(request.method, method)
        self.assertEqual(request.url.path, "/api_sellers/v2/" + path)
        self.assertEqual(dict(request.url.params), dict(httpx.QueryParams(params)))
        self.assertEqual(request.headers["Authorization"], "synthetic-test-key")
        if body is None:
            self.assertEqual(request.content, b"")
        else:
            self.assertEqual(json.loads(request.content), body)
        if status == 204:
            return httpx.Response(204)
        return httpx.Response(status, json=response)

    async def test_offer_list_all_documented_filters(self):
        params = {
            "page": 2,
            "limit": 10,
            "search": "a&b",
            "category_id": 8,
            "status": "active",
            "sort": "products_count_desc",
            "delivery": "manual",
            "updated_at_from": "2026-01-01T00:00:00Z",
        }
        self.expect("GET", "offers", params=params, response=_page(_offer()["data"]))
        result = await self.offers.list(**params)
        self.assertEqual(result.data[0].id, 7)
        self.assertEqual(result.data[0].status, "future_status")
        self.assertEqual(result.data[0].model_extra, {"future": {"x": 1}})
        self.assertIsInstance(result.data[0].category, Category)
        self.assertTrue(result.pagination.has_next_page)

    async def test_offer_list_omits_unspecified_server_defaults(self):
        self.expect("GET", "offers", response=_page())
        self.assertEqual((await self.offers.list()).data, [])

    async def test_offer_get(self):
        self.expect("GET", "offers/7", response=_offer())
        self.assertEqual((await self.offers.get(7)).id, 7)

    async def test_create_offer_uses_official_example_and_preserves_null(self):
        body = _create_body() | {
            "cover_image_en": None,
            "currency": "RUB",
            "notification_settings": {"email": None, "type": "email"},
        }
        self.expect("POST", "offers", body=body, response=_offer())
        result = await self.offers.create(OfferCreate.model_validate(body))
        self.assertEqual(result.id, 7)
        self.assertNotIn("instructions_ru", body)

    async def test_patch_offer_partial_and_explicit_null(self):
        body = {
            "min_quantity": None,
            "notification_settings": {"is_default": True, "is_enabled": True},
            "pre_payment_settings": None,
        }
        self.expect("PATCH", "offers/7", body=body, response=_offer())
        self.assertEqual((await self.offers.patch(7, OfferPatch.model_validate(body))).id, 7)

    async def test_all_batch_offer_endpoints_and_maximum(self):
        for method, path, ids in (
            (self.offers.batch_activate, "offers/batch_activate", [7]),
            (self.offers.batch_pause, "offers/batch_pause", [7, 8]),
            (self.offers.batch_delete, "offers/batch_delete", list(range(1, 101))),
        ):
            with self.subTest(path=path):
                self.expect("POST", path, body={"offer_ids": ids}, response=_JOB)
                result = await method(ids)
                self.assertIs(result.success, True)
                self.assertEqual(result.job_id, "job-123")
                self.assertEqual(result.model_extra, {"queue": "future-field"})

    async def test_offer_inputs_validation_never_calls_transport(self):
        for value in (0, -1, True, 1.0, "1"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    await self.offers.get(value)
        for ids in (
            [],
            [True],
            [0],
            list(range(1, 102)),
            {1: "x"},
            "123",
            bytearray(b"1"),
            memoryview(b"1"),
        ):
            with self.subTest(ids=ids):
                with self.assertRaises(ValueError):
                    await self.offers.batch_pause(ids)
        for filters in (
            {"status": "archived"},
            {"sort": "name"},
            {"delivery": "other"},
            {"limit": True},
            {"page": 0},
            {"category_id": -1},
        ):
            with self.subTest(filters=filters):
                with self.assertRaises(ValueError):
                    await self.offers.list(**filters)
        self.assertEqual(self.calls, [])

    async def test_request_schema_validation_and_omission(self):
        with self.assertRaises(ValidationError):
            await self.offers.create({"title_ru": "incomplete"})
        for patch in (
            {"title_ru": None},
            {"notification_settings": {"is_disabled": None}},
            {"price": float("inf")},
            {"quantity": -1},
            {"category_id": True},
            {"min_quantity": 5, "max_quantity": 4},
            {"delivery": "invalid"},
            {"nonexistent": 1},
        ):
            with self.subTest(patch=patch):
                with self.assertRaises(ValidationError):
                    await self.offers.patch(7, patch)
        self.assertEqual(self.calls, [])

    async def test_failed_or_malformed_job_acknowledgement_is_not_success(self):
        for reply in (
            {"success": False, "job_id": "j"},
            {"success": 1, "job_id": "j"},
            {"success": True, "job_id": ""},
            {"success": True},
        ):
            with self.subTest(reply=reply):
                self.expect(
                    "POST", "offers/batch_activate", body={"offer_ids": [7]}, response=reply
                )
                with self.assertRaises(ValidationError):
                    await self.offers.batch_activate([7])
        self.assertEqual(len(self.calls), 4)

    async def test_inventory_list_no_undocumented_pagination_or_defaults(self):
        for method, path, args in (
            (self.inventory.list_products, "offers/7/products", (7,)),
            (
                self.inventory.list_splitted_products,
                "offers/7/variants/3/splitted_products",
                (7, 3),
            ),
        ):
            with self.subTest(path=path):
                self.assertNotIn("page", inspect.signature(method).parameters)
                self.assertNotIn("limit", inspect.signature(method).parameters)
                self.expect("GET", path, response=_page(_PRODUCT))
                result = await method(*args)
                self.assertEqual(result.data[0].id, 4)
                self.assertEqual(result.data[0].value, "synthetic-test-code")
                self.assertNotIn("synthetic-test-code", repr(result.data[0]))
                self.assertEqual(result.pagination.page, 2)
                params = {"status": "sold", "sort_column": "created_at", "sort_direction": "asc"}
                self.expect("GET", path, params=params, response=_page())
                self.assertEqual((await method(*args, **params)).data, [])

    async def test_inventory_create_both_204_endpoints(self):
        for method, path, args in (
            (self.inventory.create_products, "offers/7/products", (7,)),
            (
                self.inventory.create_splitted_products,
                "offers/7/variants/3/splitted_products",
                (7, 3),
            ),
        ):
            with self.subTest(path=path):
                self.expect(
                    "POST",
                    path,
                    body={"products": [{"value": "abc"}, {"value": "xyz"}]},
                    status=204,
                )
                self.assertIsNone(
                    await method(*args, [ProductInput(value="abc"), {"value": "xyz"}])
                )

    async def test_inventory_archive_both_endpoints_explicit_selection(self):
        self.expect(
            "DELETE",
            "offers/7/products",
            body={"product_ids": [4, 5], "delete_all": "false"},
            response=_JOB,
        )
        self.assertEqual(
            (
                await self.inventory.archive_products(7, product_ids=[4, 5], delete_all="false")
            ).job_id,
            "job-123",
        )
        self.expect(
            "DELETE",
            "offers/7/variants/3/splitted_products",
            body={"delete_all": "true"},
            response=_JOB,
        )
        self.assertEqual(
            (await self.inventory.archive_splitted_products(7, 3, delete_all="true")).job_id,
            "job-123",
        )

    async def test_inventory_invalid_targets_and_content(self):
        for kwargs in (
            {},
            {"product_ids": []},
            {"product_ids": [0]},
            {"delete_all": True},
            {"delete_all": "true", "product_ids": [4]},
            {"product_ids": [True]},
            {"product_ids": bytearray(b"1")},
            {"product_ids": memoryview(b"1")},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    await self.inventory.archive_products(7, **kwargs)
        with self.assertRaises(ValueError):
            await self.inventory.list_splitted_products(7, False)
        with self.assertRaises(ValueError):
            await self.inventory.list_products(7, status="archived")
        with self.assertRaises(ValidationError):
            await self.inventory.create_products(7, [{"value": None}])
        self.assertEqual(self.calls, [])

    async def test_categories_list_search_and_filters(self):
        self.expect(
            "GET",
            "categories",
            params={"parent_id": 8, "page": 2, "limit": 10},
            response=_page(_CATEGORY),
        )
        result = await self.categories.list(parent_id=8, page=2, limit=10)
        self.assertEqual(result.data[0].fee, 0.1)
        self.assertEqual(result.data[0].model_extra, {"future": "retained"})
        self.expect(
            "GET", "categories/search", params={"q": "тест & test", "page": 2}, response=_page()
        )
        self.assertEqual((await self.categories.search("тест & test", page=2)).data, [])
        self.expect("GET", "categories", response=_page())
        self.assertEqual((await self.categories.list()).data, [])
        before = len(self.calls)
        with self.assertRaises(ValueError):
            await self.categories.list(parent_id=False)
        with self.assertRaises(ValueError):
            await self.categories.search("x", page=0)
        self.assertEqual(len(self.calls), before)

    async def test_jobs_result_updates_and_response_identity(self):
        for status in ("pending", "completed", "failed", "future_status"):
            self.expect(
                "GET",
                "async_job_results/job-123",
                response={
                    "data": {
                        "job_id": "job-123",
                        "status": status,
                        "results": {"operation": {"records": [1, 2]}},
                    }
                },
            )
            result = await self.jobs.get("job-123")
            self.assertEqual(result.status, status)
            self.assertEqual(result.results["operation"], {"records": [1, 2]})
        self.expect(
            "GET",
            "async_job_results/job-123",
            response={"data": {"job_id": "wrong", "status": "completed", "results": {}}},
        )
        with self.assertRaises(V2ResponseError):
            await self.jobs.get("job-123")
        for job_id in ("", " ", "../x", "x?y", "x/y", None):
            with self.assertRaises(ValueError):
                await self.jobs.get(job_id)
        self.assertEqual(len(self.calls), 5)

    async def test_job_result_missing_documented_required_fields(self):
        self.expect(
            "GET",
            "async_job_results/job-123",
            response={"data": {"job_id": "job-123", "status": "completed"}},
        )
        with self.assertRaises(ValidationError):
            await self.jobs.get("job-123")
        with self.assertRaises(ValidationError):
            JobEnqueued.model_validate({"success": True, "job_id": "   "})
