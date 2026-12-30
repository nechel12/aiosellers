"""Offline GraphQL-response fixtures through the real PlayerOK transport/API layers."""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, mock

import httpx

from aiosellers.playerok import Playerok
from aiosellers.playerok.core.config import PlayerokConfig
from aiosellers.playerok.core.exceptions import (
    DealStatusNotConfirmedError,
    GraphQLError,
    PaginationError,
    RequestFailedError,
    UnsupportedPaymentProvider,
)
from aiosellers.playerok.raw import RawAPI
from aiosellers.playerok.schemas import (
    ItemDealStatuses,
    SortDirections,
    TransactionOperations,
    TransactionPaymentMethodIds,
    TransactionProviderDirections,
    TransactionProviderIds,
    TransactionStatuses,
)
from aiosellers.playerok.transport import PlayerokTransport


def response(operation, payload):
    return httpx.Response(200, json={"data": {operation: payload}})


def transaction(id_, status="PENDING"):
    return {
        "id": id_,
        "operation": "WITHDRAW",
        "direction": "OUT",
        "providerId": "LOCAL",
        "status": status,
        "value": 123.5,
        "createdAt": "2026-01-02T03:04:05Z",
    }


def card(id_):
    return {
        "id": id_,
        "cardFirstSix": "000000",
        "cardLastFour": "0000",
        "cardType": "MIR",
        "isChosen": False,
    }


def page(operation, rows, cursor=None, has_next=False):
    return response(
        operation,
        {
            "edges": [{"node": row} for row in rows],
            "pageInfo": {"hasNextPage": has_next, "endCursor": cursor},
            "totalCount": len(rows),
        },
    )


def deal(id_, status):
    return {"id": id_, "status": status, "direction": "OUT", "hasProblem": False}


class TransactionFixtureTests(IsolatedAsyncioTestCase):
    def make_client(self, *replies):
        # The real transport's retry logic operates against a completely fake
        # HTTP client. Neither the host nor the synthetic token can be used.
        http = SimpleNamespace(post=mock.AsyncMock(side_effect=replies), aclose=mock.AsyncMock())
        with mock.patch("tls_requests.AsyncClient", return_value=http):
            transport = PlayerokTransport(
                "test-token", PlayerokConfig(base_url="https://example.invalid/")
            )
        client = Playerok("test-token")
        client._transport = transport
        client._raw = RawAPI(transport)
        client._me_id = "fixture-user"
        self.addAsyncCleanup(client.close)
        return client, http.post

    @staticmethod
    def requests(post):
        return [call.kwargs["json"] for call in post.await_args_list]

    async def test_list_filters_and_two_pages_preserve_mapping(self):
        client, post = self.make_client(
            page("transactions", [transaction("t1")], "a", True),
            page("transactions", [transaction("t2", "CONFIRMED")]),
        )
        result = await client.transactions.list(
            limit=3,
            cursor="start",
            operation=[TransactionOperations.WITHDRAW],
            status=[TransactionStatuses.PENDING, TransactionStatuses.CONFIRMED],
            provider_id=[TransactionProviderIds.LOCAL],
            min_value=1,
            max_value=500,
            from_date=datetime(2026, 1, 1, tzinfo=timezone.utc),
            to_date=datetime(2026, 1, 3, tzinfo=timezone.utc),
        )
        self.assertEqual([x.id for x in result], ["t1", "t2"])
        self.assertEqual(result[1].status, TransactionStatuses.CONFIRMED)
        self.assertEqual(result[0].value, 123.5)
        self.assertEqual(result[0].created_at, datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc))
        requests = self.requests(post)
        self.assertEqual(
            [r["variables"]["pagination"] for r in requests],
            [
                {"first": 3, "after": "start"},
                {"first": 2, "after": "a"},
            ],
        )
        filters = requests[0]["variables"]["filter"]
        self.assertEqual(filters["userId"], "fixture-user")
        self.assertEqual(filters["operation"], ["WITHDRAW"])
        self.assertEqual(filters["status"], ["PENDING", "CONFIRMED"])
        self.assertEqual(filters["providerId"], ["LOCAL"])
        self.assertEqual(filters["value"], {"min": "1", "max": "500"})
        self.assertIn("dateRange", filters)

    async def test_iterator_empty_and_cycle(self):
        client, post = self.make_client(
            page("transactions", [transaction("t1")], "a", True),
            page("transactions", [transaction("t2")], "b", True),
            page("transactions", [transaction("t1")], "a", True),
            page("transactions", []),
        )
        got = []
        with self.assertRaises(PaginationError):
            async for row in client.transactions.iter():
                got.append(row.id)
        self.assertEqual(got, ["t1", "t2"])
        self.assertEqual(post.await_count, 3)
        self.assertEqual([row async for row in client.transactions.iter()], [])

    async def test_empty_zero_limit_and_successful_final_page(self):
        client, post = self.make_client(
            page("transactions", []),
            page("transactions", [transaction("one")]),
            page("transactions", [transaction("two")]),
            page("verifiedCards", []),
            page("verifiedCards", [card("one")]),
        )
        self.assertEqual(await client.transactions.list(limit=0), [])
        self.assertEqual(await client.transactions.cards(limit=0), [])
        self.assertEqual(post.await_count, 0)
        self.assertEqual(await client.transactions.list(), [])
        self.assertEqual([row.id for row in await client.transactions.list(limit=1)], ["one"])
        self.assertEqual([row.id async for row in client.transactions.iter()], ["two"])
        self.assertEqual(await client.transactions.cards(), [])
        self.assertEqual([row.id for row in await client.transactions.cards(limit=1)], ["one"])
        self.assertEqual(post.await_count, 5)

    async def test_list_null_next_cursor_and_missing_payload(self):
        client, post = self.make_client(
            page("transactions", [transaction("t1")], None, True),
            response("transactions", None),
        )
        with self.assertRaises(PaginationError):
            await client.transactions.list(limit=5)
        self.assertEqual(post.await_count, 1)
        with self.assertRaises(RequestFailedError):
            await client.transactions.list()
        self.assertEqual(post.await_count, 2)

    async def test_verified_cards_paginate_and_guard_invalid_cursor(self):
        client, post = self.make_client(
            page("verifiedCards", [card("c1")], "a", True),
            page("verifiedCards", [card("c2")]),
            page("verifiedCards", [card("c1")], "a", True),
            page("verifiedCards", [card("c2")], "a", True),
            response("verifiedCards", None),
        )
        cards = await client.transactions.cards(limit=5, direction=SortDirections.DESC)
        self.assertEqual([c.id for c in cards], ["c1", "c2"])
        self.assertEqual(cards[0].card_last_four, "0000")
        reqs = self.requests(post)
        self.assertEqual(reqs[0]["variables"]["sort"], {"direction": "DESC"})
        self.assertEqual(reqs[1]["variables"]["pagination"]["after"], "a")
        with self.assertRaises(PaginationError):
            await client.transactions.cards(limit=5)
        with self.assertRaises(RequestFailedError):
            await client.transactions.cards()

    async def test_providers_and_sbp_bank_list(self):
        provider = {
            "id": "LOCAL",
            "name": "Fixture provider",
            "fee": 0.1,
            "props": {"requiredUserData": {"email": False, "phoneNumber": False}},
            "limits": {"incoming": {"min": 1, "max": 10}, "outgoing": {"min": 2, "max": 20}},
        }
        client, post = self.make_client(
            response("transactionProviders", [provider]),
            response("sbpBankMembers", [{"id": "bank-fixture", "name": "Fixture bank"}]),
        )
        result = await client.transactions.providers(TransactionProviderDirections.OUT)
        self.assertEqual(result[0].id, TransactionProviderIds.LOCAL)
        self.assertEqual(result[0].limits.outgoing.min, 2)
        self.assertEqual((await client.transactions.sbp_banks())[0].id, "bank-fixture")
        self.assertEqual(self.requests(post)[0]["variables"]["filter"]["direction"], "OUT")

    async def test_withdraw_request_and_cancel_return_acknowledged_fixture(self):
        client, post = self.make_client(
            response("requestWithdrawal", transaction("t1")),
            response("removeTransaction", transaction("t1", "ROLLED_BACK")),
        )
        row = await client.transactions.withdraw(
            provider=TransactionProviderIds.LOCAL,
            account="fixture-account",
            value=123,
            payment_method_id=TransactionPaymentMethodIds.MIR,
            sbp_bank_member_id="fixture-bank",
        )
        self.assertEqual(row.status, TransactionStatuses.PENDING)
        result = await row.cancel()
        self.assertEqual(result.id, "t1")
        self.assertEqual(result.status, TransactionStatuses.ROLLED_BACK)
        reqs = self.requests(post)
        self.assertEqual(
            reqs[0]["variables"]["input"],
            {
                "provider": "LOCAL",
                "account": "fixture-account",
                "value": 123,
                "providerData": {"paymentMethodId": "MIR", "sbpBankMemberId": "fixture-bank"},
            },
        )
        self.assertEqual(
            [r["operationName"] for r in reqs],
            [
                "requestWithdrawal",
                "removeTransaction",
            ],
        )
        self.assertEqual(reqs[1]["variables"], {"id": "t1"})

    async def test_mutation_failure_is_single_post_and_no_ack_raises(self):
        client, post = self.make_client(
            TimeoutError("synthetic transport failure"),
            response("requestWithdrawal", None),
            response("removeTransaction", None),
            httpx.Response(200, json={"errors": [{"message": "fixture rejected"}]}),
            response("deleteCard", True),
            response("deleteCard", False),
        )
        kwargs = dict(provider=TransactionProviderIds.LOCAL, account="fixture-account", value=1)
        with self.assertRaises(UnsupportedPaymentProvider):
            await client.transactions.withdraw(
                **(kwargs | {"provider": TransactionProviderIds.USDT})
            )
        self.assertEqual(post.await_count, 0)
        with self.assertRaises(RequestFailedError):
            await client.transactions.withdraw(**kwargs)
        self.assertEqual(post.await_count, 1)
        with self.assertRaises(RequestFailedError):
            await client.transactions.withdraw(**kwargs)
        self.assertEqual(post.await_count, 2)
        with self.assertRaises(RequestFailedError):
            await client.transactions.cancel("fixture")
        self.assertEqual(post.await_count, 3)
        with self.assertRaises(GraphQLError):
            await client.transactions.cancel("fixture")
        self.assertEqual(post.await_count, 4)
        self.assertTrue(await client.transactions.delete_card("fixture"))
        self.assertFalse(await client.transactions.delete_card("fixture"))
        self.assertEqual(post.await_count, 6)

    async def test_delete_card_unknown_acknowledgement_is_not_success(self):
        client, post = self.make_client(
            response("deleteCard", None),
            response("deleteCard", "unexpected"),
        )
        for expected_count in (1, 2):
            with self.assertRaises(RequestFailedError):
                await client.transactions.delete_card("fixture")
            self.assertEqual(post.await_count, expected_count)

    async def test_raw_deal_queries_and_mutation_payloads(self):
        client, post = self.make_client(
            page("deals", [deal("d1", "PAID")]),
            response("deals", None),
            response("deal", None),
            response("reportDealProblem", deal("d1", "PAID") | {"hasProblem": True}),
            response("reportDealProblem", None),
            response("createDeal", transaction("t1")),
            response("createDeal", None),
        )
        raw = client._require_raw().deals
        page_result = await raw.get_deals("fixture-user")
        self.assertEqual(page_result.deals[0].id, "d1")
        self.assertIsNone(await raw.get_deals("fixture-user"))
        self.assertIsNone(await raw.get_deal("not-found"))
        acknowledged = await raw.report_problem("d1", "fixture-description", "type-fixture")
        self.assertTrue(acknowledged.has_problem)
        self.assertIsNone(await raw.report_problem("d1", "fixture-description", "type-fixture"))
        with self.assertRaises(UnsupportedPaymentProvider):
            await raw.create_deal("i1", TransactionProviderIds.USDT)
        self.assertEqual(post.await_count, 5)
        created = await raw.create_deal(
            "i1",
            TransactionProviderIds.LOCAL,
            obtaining_fields={"field-fixture": "value-fixture"},
            comment_from_buyer="fixture-comment",
            payment_method_id=TransactionPaymentMethodIds.MIR,
        )
        self.assertEqual(created.id, "t1")
        self.assertIsNone(await raw.create_deal("i1", TransactionProviderIds.LOCAL))
        reqs = self.requests(post)
        self.assertEqual(
            reqs[3]["variables"]["input"],
            {
                "dealId": "d1",
                "description": "fixture-description",
                "problemTypeId": "type-fixture",
            },
        )
        self.assertEqual(
            reqs[5]["variables"]["input"],
            {
                "itemId": "i1",
                "transactionProviderId": "LOCAL",
                "obtainingFields": [{"fieldId": "field-fixture", "value": "value-fixture"}],
                "commentFromBuyer": "fixture-comment",
                "transactionProviderData": {"paymentMethodId": "MIR"},
            },
        )
        self.assertEqual(post.await_count, 7)

    async def test_deal_status_mutation_uses_exact_ack_or_one_reconciliation_read(self):
        client, post = self.make_client(
            response("updateDeal", deal("d1", "SENT")),
            response("updateDeal", None),
            response("deal", deal("d1", "PAID")),
            response("updateDeal", None),
            response("deal", deal("d1", "ROLLED_BACK")),
            TimeoutError("fixture timeout"),
        )
        self.assertEqual((await client.deals.complete("d1")).status, ItemDealStatuses.SENT)
        with self.assertRaises(DealStatusNotConfirmedError):
            await client.deals.confirm("d1")
        self.assertEqual((await client.deals.cancel("d1")).status, ItemDealStatuses.ROLLED_BACK)
        with self.assertRaises(RequestFailedError):
            await client.deals.complete("d1")
        reqs = self.requests(post)
        self.assertEqual(
            [r["operationName"] for r in reqs],
            [
                "updateDeal",
                "updateDeal",
                "deal",
                "updateDeal",
                "deal",
                "updateDeal",
            ],
        )
        self.assertEqual(
            [r["variables"]["input"]["status"] for r in reqs if r["operationName"] == "updateDeal"],
            ["SENT", "CONFIRMED", "ROLLED_BACK", "SENT"],
        )
        self.assertEqual(post.await_count, 6)
