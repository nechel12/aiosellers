from __future__ import annotations

import builtins
from datetime import datetime
from typing import TYPE_CHECKING, AsyncIterator

from ..core.pagination import next_cursor
from ..entities.transaction import Transaction
from ..schemas import (
    SBPBankMember,
    SortDirections,
    TransactionOperations,
    TransactionPaymentMethodIds,
    TransactionProvider,
    TransactionProviderDirections,
    TransactionProviderIds,
    TransactionStatuses,
    UserBankCard,
)

if TYPE_CHECKING:
    from ..playerok import Playerok


class TransactionAPI:
    def __init__(self, client: Playerok) -> None:
        self._client = client

    def _create(self, schema) -> Transaction:
        transaction = Transaction(
            id=schema.id,
            status=schema.status,
            operation=schema.operation,
            direction=schema.direction,
            value=schema.value,
            provider_id=schema.provider_id,
            created_at=schema.created_at,
        )
        transaction._client = self._client
        return transaction

    async def list(
        self,
        *,
        limit: int = 24,
        cursor: str | None = None,
        operation: builtins.list[TransactionOperations] | None = None,
        status: builtins.list[TransactionStatuses] | None = None,
        provider_id: builtins.list[TransactionProviderIds] | None = None,
        min_value: int | None = None,
        max_value: int | None = None,
        from_date: datetime | None = None,
        to_date: datetime | None = None,
    ) -> builtins.list[Transaction]:
        result: builtins.list[Transaction] = []
        remain = limit
        current_cursor = cursor
        seen_cursors: set[str] = {cursor} if cursor is not None else set()

        while remain > 0:
            response = await self._client._require_raw().transactions.get_transactions(
                user_id=self._client._require_me_id(),
                count=min(24, remain),
                operation=operation,
                min_value=min_value,
                max_value=max_value,
                provider_id=provider_id,
                status=status,
                after_cursor=current_cursor,
                from_date=from_date,
                to_date=to_date,
            )
            if response is None or not response.transactions:
                break
            upcoming_cursor = next_cursor(response.page_info, seen_cursors)
            for schema in response.transactions:
                result.append(self._create(schema))
                if len(result) >= limit:
                    break
            if len(result) >= limit:
                break
            remain -= len(response.transactions)
            current_cursor = upcoming_cursor
            if current_cursor is None:
                break
        return result[:limit]

    async def iter(
        self,
        *,
        cursor: str | None = None,
        operation: builtins.list[TransactionOperations] | None = None,
        status: builtins.list[TransactionStatuses] | None = None,
        provider_id: builtins.list[TransactionProviderIds] | None = None,
        min_value: int | None = None,
        max_value: int | None = None,
        from_date: datetime | None = None,
        to_date: datetime | None = None,
    ) -> AsyncIterator[Transaction]:
        current_cursor = cursor
        seen_cursors: set[str] = {cursor} if cursor is not None else set()
        while True:
            response = await self._client._require_raw().transactions.get_transactions(
                user_id=self._client._require_me_id(),
                operation=operation,
                min_value=min_value,
                max_value=max_value,
                provider_id=provider_id,
                status=status,
                after_cursor=current_cursor,
                from_date=from_date,
                to_date=to_date,
            )
            if response is None or not response.transactions:
                return
            upcoming_cursor = next_cursor(response.page_info, seen_cursors)
            for schema in response.transactions:
                yield self._create(schema)
            current_cursor = upcoming_cursor
            if current_cursor is None:
                break

    async def providers(
        self, direction: TransactionProviderDirections = TransactionProviderDirections.IN
    ) -> builtins.list[TransactionProvider]:
        return await self._client._require_raw().transactions.get_transaction_providers(direction)

    async def sbp_banks(self) -> builtins.list[SBPBankMember]:
        return await self._client._require_raw().transactions.get_sbp_bank_members()

    async def cards(
        self,
        *,
        limit: int = 24,
        cursor: str | None = None,
        direction: SortDirections = SortDirections.ASC,
    ) -> builtins.list[UserBankCard]:
        result: builtins.list[UserBankCard] = []
        remain = limit
        current_cursor = cursor
        seen_cursors: set[str] = {cursor} if cursor is not None else set()
        while remain > 0:
            response = await self._client._require_raw().transactions.get_verified_cards(
                count=min(24, remain),
                after_cursor=current_cursor,
                direction=direction,
            )
            if response is None or not response.bank_cards:
                break
            upcoming_cursor = next_cursor(response.page_info, seen_cursors)
            result.extend(response.bank_cards)
            if len(result) >= limit:
                break
            remain -= len(response.bank_cards)
            current_cursor = upcoming_cursor
            if current_cursor is None:
                break
        return result[:limit]

    async def delete_card(self, card_id: str) -> bool:
        return await self._client._require_raw().transactions.delete_card(card_id)

    async def withdraw(
        self,
        *,
        provider: TransactionProviderIds,
        account: str,
        value: int,
        payment_method_id: TransactionPaymentMethodIds | None = None,
        sbp_bank_member_id: str | None = None,
    ) -> Transaction:
        schema = await self._client._require_raw().transactions.request_withdrawal(
            provider=provider,
            account=account,
            value=value,
            payment_method_id=payment_method_id,
            sbp_bank_member_id=sbp_bank_member_id,
        )
        return self._create(schema)

    async def cancel(self, transaction_id: str) -> Transaction:
        schema = await self._client._require_raw().transactions.remove_transaction(transaction_id)
        return self._create(schema)
