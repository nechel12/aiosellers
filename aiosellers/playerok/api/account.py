from __future__ import annotations

from typing import TYPE_CHECKING

from ..core.pagination import next_cursor
from ..entities.user import User
from ..schemas import Account, AccountProfile, Review, ReviewStatuses, SortDirections

if TYPE_CHECKING:
    from ..playerok import Playerok


class AccountAPI:
    def __init__(self, client: Playerok) -> None:
        self._client = client

    async def me(self) -> Account:
        return await self._client._require_raw().account.get_me()

    async def profile(self) -> AccountProfile:
        me = await self.me()
        profile = await self._client._require_raw().account.get_account(me.username)
        if profile is None:
            raise RuntimeError(f"Account {me.username} was not found")
        return profile

    async def get_user(
        self,
        user_id: str | None = None,
        *,
        username: str | None = None,
        force_refresh: bool = False,
    ) -> User:
        if user_id is None and username is None:
            raise ValueError("Either user_id or username must be provided")

        if user_id and not force_refresh and self._client._use_identity_map:
            cached = self._client._identity_maps.users.get(user_id)
            if cached:
                return cached

        profile = await self._client._require_raw().account.get_user(id=user_id, username=username)
        cached = (
            self._client._identity_maps.users.get(user_id)
            if user_id and self._client._use_identity_map
            else None
        )
        if profile is None:
            if user_id:
                # Create stub user with just ID
                user = cached or User(id=user_id)
            else:
                raise ValueError(f"User with username '{username}' not found")
        else:
            user = cached or User(id=profile.id)
            user.username = profile.username
            user.avatar_url = profile.avatar_url
            user.role = profile.role
            user.is_online = profile.is_online
            user.is_blocked = profile.is_blocked
            user.rating = profile.rating
            user.reviews_count = profile.reviews_count

        user._client = self._client

        if self._client._use_identity_map:
            self._client._identity_maps.users.set(user.id, user)

        return user

    async def reviews(
        self,
        *,
        limit: int = 24,
        cursor: str | None = None,
        status: ReviewStatuses | None = ReviewStatuses.APPROVED,
        comment_required: bool = False,
        rating: int | None = None,
        game_id: str | None = None,
        category_id: str | None = None,
        min_item_price: int | None = None,
        max_item_price: int | None = None,
        sort_direction: SortDirections = SortDirections.DESC,
        sort_field: str = "createdAt",
    ) -> list[Review]:
        result: list[Review] = []
        remain = limit
        current_cursor = cursor
        seen_cursors: set[str] = {cursor} if cursor is not None else set()
        while remain > 0:
            response = await self._client._require_raw().account.get_reviews(
                self._client._require_me_id(),
                count=min(24, remain),
                after_cursor=current_cursor,
                status=status,
                comment_required=comment_required,
                rating=rating,
                game_id=game_id,
                category_id=category_id,
                min_item_price=min_item_price,
                max_item_price=max_item_price,
                sort_direction=sort_direction,
                sort_field=sort_field,
            )
            if response is None or not response.reviews:
                break
            upcoming_cursor = next_cursor(response.page_info, seen_cursors)
            result.extend(response.reviews)
            if len(result) >= limit:
                break
            remain -= len(response.reviews)
            current_cursor = upcoming_cursor
            if current_cursor is None:
                break
        return result[:limit]
