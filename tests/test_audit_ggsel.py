"""Offline regression tests for GGsel pagination, checkpoints and write acknowledgements."""

import unittest
from unittest.mock import AsyncMock, Mock

from aiosellers.core.state import MemoryStateStore
from aiosellers.ggsel.core.exceptions import RequestFailedError, UnauthorizedError
from aiosellers.ggsel.listener import EventListener
from aiosellers.ggsel.raw.chats import RawChatService
from aiosellers.ggsel.raw.products import RawProductService
from aiosellers.ggsel.schemas import (
    CategoriesResponse,
    PriceUpdateResponse,
    ProductData,
    ProductDataResponse,
    ProductListResponse,
    ProductRow,
    ReviewsResponse,
    SellerGoodsResponse,
    TaskStatusResponse,
)
from tests.test_ggsel import _chat_item, _client, _FakeRaw, _review, _row, _sale


def page_ids(page, count, size=300):
    start = (page - 1) * count
    return range(start + 1, min(size, start + count) + 1)


class TestGGselPagination(unittest.IsolatedAsyncioTestCase):
    async def test_fixed_page_geometry(self):
        raw = _FakeRaw()

        async def reviews(*, page, count, **kw):
            return ReviewsResponse(
                total_pages=(300 + count - 1) // count,
                reviews=[_review(i) for i in page_ids(page, count)],
            )

        async def products(*, page, count, **kw):
            return ProductListResponse(
                total_pages=(300 + count - 1) // count,
                rows=[ProductRow(id_goods=i) for i in page_ids(page, count)],
            )

        async def goods(seller_id, *, page, rows, **kw):
            return SellerGoodsResponse(
                pages=(300 + rows - 1) // rows,
                rows=[ProductRow(id_goods=i) for i in page_ids(page, rows)],
            )

        async def categories(*, page, count, **kw):
            return CategoriesResponse(category=[{"id": i} for i in page_ids(page, count)])

        raw.reviews.reviews = AsyncMock(side_effect=reviews)
        raw.products.list_products = AsyncMock(side_effect=products)
        raw.products.seller_goods = AsyncMock(side_effect=goods)
        raw.categories.categories = AsyncMock(side_effect=categories)
        client = _client(raw)
        cases = [
            (client.reviews.list, 51),
            (client.products.list, 51),
            (client.products.my, 101),
            (client.categories.list, 101),
        ]
        for fetch, limit in cases:
            with self.subTest(fetch=fetch.__name__):
                self.assertEqual(
                    [x.id for x in await fetch(limit=limit)], list(range(1, limit + 1))
                )

    async def test_forward_and_backward_chat_history(self):
        raw = _FakeRaw()

        async def history(chat_id, *, from_id=None, to_id=None, newer=None, count=100):
            ids = [
                i
                for i in range(1, 251)
                if (from_id is None or i > from_id) and (to_id is None or i <= to_id)
            ]
            return [_row(i, buyer=1) for i in (ids[:count] if newer else ids[-count:])]

        raw.chats.history = AsyncMock(side_effect=history)
        client = _client(raw)
        self.assertEqual(
            [x.id for x in await client.chats.history(7, limit=150, from_id=10, newer=True)],
            list(range(11, 161)),
        )
        self.assertEqual(
            [x.id for x in await client.chats.history(7, limit=150, to_id=230, newer=False)],
            list(range(81, 231)),
        )


class TestGGselCheckpoints(unittest.IsolatedAsyncioTestCase):
    async def test_bounded_history_resumes_after_restart_without_changed_metadata(self):
        store = MemoryStateStore()
        raw = _FakeRaw()
        raw.chats.items = [_chat_item(cnt_msg=1)]
        raw.chats.history_rows = [_row(1, buyer=1)]

        async def history(chat_id, *, from_id=None, count=100, **kw):
            rows = [r for r in raw.chats.history_rows if r.id > (from_id or 0)]
            return rows[:count]

        raw.chats.history = AsyncMock(side_effect=history)

        def listener():
            return EventListener(_client(raw), state=store, history_limit=2, history_batches=1)

        first = listener()
        await first.tick(sales=False, reviews=False)
        raw.chats.history_rows.extend(_row(i, buyer=1) for i in range(2, 7))
        raw.chats.items = [_chat_item(cnt_msg=6, cnt_new=0)]
        events = await first.tick(sales=False, reviews=False)
        self.assertEqual([e.message.id for e in events], [2, 3])
        restarted = listener()
        for expected in ([4, 5], [6], [], []):
            events = await restarted.tick(sales=False, reviews=False)
            self.assertEqual([e.message.id for e in events], expected)

    async def test_small_state_limit_deduplicates_visible_windows_and_survives_restart(self):
        store = MemoryStateStore()
        raw = _FakeRaw()
        raw.sales.sales = [_sale(1), _sale(2)]
        raw.reviews.pages = {1: ReviewsResponse(reviews=[_review(1), _review(2)])}
        first = EventListener(_client(raw), state=store, state_limit=1)
        self.assertEqual(await first.tick(messages=False), [])
        self.assertEqual(await first.tick(messages=False), [])
        raw.sales.sales = [_sale(3), _sale(3), _sale(2)]
        raw.reviews.pages[1] = ReviewsResponse(reviews=[_review(3), _review(3), _review(2)])
        events = await first.tick(messages=False)
        self.assertEqual(len(events), 2)
        self.assertEqual((events[0].sale.invoice_id, events[1].review.id), (3, 3))
        self.assertEqual(await first.tick(messages=False), [])
        restarted = EventListener(_client(raw), state=store, state_limit=1)
        self.assertEqual(await restarted.tick(messages=False), [])

    async def test_fatal_later_collector_rolls_back_unsent_prior_events(self):
        store = MemoryStateStore()
        raw = _FakeRaw()
        raw.chats.items = [_chat_item(cnt_msg=1)]
        raw.chats.history_rows = [_row(1, buyer=1)]
        listener = EventListener(_client(raw), state=store)
        await listener.tick()
        raw.chats.items = [_chat_item(cnt_msg=2)]
        raw.chats.history_rows.extend([_row(2, buyer=1)])
        old_sales = raw.sales.last_sales
        raw.sales.last_sales = AsyncMock(side_effect=UnauthorizedError("mock auth failure"))
        with self.assertRaises(UnauthorizedError):
            await listener.tick()
        self.assertEqual((await store.get("ggsel:42:listener"))["chats"]["7"]["last_id"], 1)
        self.assertEqual(listener._chats[7].last_id, 1)
        raw.sales.last_sales = old_sales
        events = await listener.tick()
        self.assertEqual([e.message.id for e in events], [2])


class TestGGselWriteAcknowledgement(unittest.IsolatedAsyncioTestCase):
    async def test_send_requires_valid_acknowledgement_without_retry(self):
        transport = Mock()
        transport.request = AsyncMock(return_value="unexpected payload")
        service = RawChatService(transport)
        for payload in (
            "unexpected payload",
            {},
            {"retval": None},
            {"retval": "invalid"},
            {"retval": -1},
        ):
            with self.subTest(payload=payload):
                transport.request.return_value = payload
                transport.request.reset_mock()
                with self.assertRaises(RequestFailedError):
                    await service.send_message(7, "hello")
                transport.request.assert_awaited_once()
                self.assertFalse(transport.request.call_args.kwargs["retry"])
        transport.request.return_value = {"retval": 1}
        self.assertEqual((await service.send_message(7, "hello")).retval, 1)

    async def test_price_update_waits_for_confirmed_server_price(self):
        raw = _FakeRaw()
        raw.products.data_response = ProductDataResponse(product=ProductData(id=1, price=10))
        client = _client(raw)
        product = await client.products.get(1)
        with self.assertRaises(RequestFailedError):
            await product.update_price(99)
        self.assertEqual(product.price, 10)
        raw.products.price_response = PriceUpdateResponse(taskId="job-1")
        self.assertEqual(await product.update_price(99), "job-1")
        self.assertEqual(product.price, 10)
        raw.products.task_response = TaskStatusResponse(TaskId="job-1", ErrorCount=1, TotalCount=1)
        self.assertEqual((await client.products.task_status("job-1")).error_count, 1)
        self.assertEqual((await client.products.get(1)).price, 10)
        self.assertEqual(raw.products.get_calls, 2)
        raw.products.data_response = ProductDataResponse(product=ProductData(id=1, price=99))
        self.assertEqual((await product.refresh()).price, 99)

    async def test_raw_price_update_requires_task_id(self):
        transport = Mock()
        transport.request = AsyncMock()
        service = RawProductService(transport)
        for payload in ("unexpected", {}, {"taskId": ""}, {"taskId": None}, {"taskId": []}):
            with self.subTest(payload=payload):
                transport.request.return_value = payload
                transport.request.reset_mock()
                with self.assertRaises(RequestFailedError):
                    await service.update_prices([{"product_id": 1, "price": 99}])
                transport.request.assert_awaited_once()
                self.assertFalse(transport.request.call_args.kwargs["retry"])
        transport.request.return_value = {"taskId": "job-1"}
        self.assertEqual(
            (await service.update_prices([{"product_id": 1, "price": 99}])).task_id, "job-1"
        )
