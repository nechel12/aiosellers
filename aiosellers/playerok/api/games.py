from __future__ import annotations

import builtins
from typing import TYPE_CHECKING, AsyncIterator

from ..core.pagination import next_cursor
from ..entities.game import (
    Game,
    GameCategory,
    GameCategoryAgreement,
    GameCategoryDataField,
    GameCategoryInstruction,
    GameCategoryObtainingType,
    GameCategoryOption,
    OptionValue,
)
from ..schemas import (
    GameCategoryDataFieldTypes,
    GameCategoryOptionTypes,
    GameType,
)

if TYPE_CHECKING:
    from ..playerok import Playerok


class GameAPI:
    def __init__(self, client: Playerok) -> None:
        self._client = client

    async def get_category(
        self,
        *,
        id: str | None = None,
        slug: str | None = None,
        game_id: str | None = None,
        force_refresh: bool = False,
    ) -> GameCategory | None:
        """Get a game category by id/slug/game_id.

        Note:
            This is a high-level wrapper over the raw service:
            `client._raw.games.get_game_category(...)`.

        Args:
            id: Category ID
            slug: Category slug
            game_id: Game ID (optional filter, depending on PlayerOK API behavior)
            force_refresh: Reserved for future caching. Currently has no effect.
        """
        _ = force_refresh  # reserved for future caching
        schema = await self._client._require_raw().games.get_game_category(
            game_id=game_id, slug=slug, id=id
        )
        if schema is None:
            return None

        category = GameCategory(
            id=schema.id,
            name=schema.name,
            slug=schema.slug,
            game_id=schema.game_id,
            game=None,
        )
        category._client = self._client
        return category

    def _create_game(self, schema) -> Game:
        from ..entities.file import File

        cached = (
            self._client._identity_maps.games.get(schema.id)
            if self._client._use_identity_map and hasattr(schema, "id")
            else None
        )
        game = cached or Game(
            id=schema.id,
            name=schema.name,
            slug=schema.slug,
            type=schema.type,
            logo=None,
            categories=[],
        )
        game.name = schema.name
        game.slug = schema.slug
        game.type = schema.type
        game.logo = File.from_schema(schema.logo) if schema.logo else None
        game._client = self._client

        existing = {category.id: category for category in game.categories}
        categories: list[GameCategory] = []
        for cat_schema in schema.categories:
            category = existing.get(cat_schema.id) or GameCategory(
                id=cat_schema.id,
                name=cat_schema.name,
                slug=cat_schema.slug,
                game_id=game.id,
                game=game,
            )
            category.name = cat_schema.name
            category.slug = cat_schema.slug
            category.game_id = game.id
            category.game = game
            category._client = self._client
            categories.append(category)
        game.categories = categories

        if self._client._use_identity_map:
            self._client._identity_maps.games.set(game.id, game)

        return game

    async def get(
        self, *, id: str | None = None, slug: str | None = None, force_refresh: bool = False
    ) -> Game | None:
        if id and not force_refresh and self._client._use_identity_map:
            cached = self._client._identity_maps.games.get(id)
            if cached:
                return cached

        schema = await self._client._require_raw().games.get_game(id, slug)
        if schema is None:
            return None

        return self._create_game(schema)

    async def list(
        self,
        *,
        limit: int = 24,
        cursor: str | None = None,
        type: GameType | None = None,
        search: str | None = None,
    ) -> builtins.list[Game]:
        result = []
        remain = limit
        current_cursor = cursor
        seen_cursors: set[str] = {cursor} if cursor is not None else set()

        while remain > 0:
            response = await self._client._require_raw().games.get_games(
                count=min(24, remain),
                cursor=current_cursor,
                type=type,
                search=search,
            )
            if response is None or not response.games:
                break
            upcoming_cursor = next_cursor(response.page_info, seen_cursors)

            for schema in response.games:
                result.append(self._create_game(schema))

            remain -= len(response.games)

            current_cursor = upcoming_cursor
            if current_cursor is None:
                break

        return result[:limit]

    async def iter(
        self,
        *,
        cursor: str | None = None,
        type: GameType | None = None,
        search: str | None = None,
    ) -> AsyncIterator[Game]:
        current_cursor = cursor
        seen_cursors: set[str] = {cursor} if cursor is not None else set()

        while True:
            response = await self._client._require_raw().games.get_games(
                cursor=current_cursor,
                type=type,
                search=search,
            )
            if response is None or not response.games:
                return
            upcoming_cursor = next_cursor(response.page_info, seen_cursors)

            for schema in response.games:
                yield self._create_game(schema)

            current_cursor = upcoming_cursor
            if current_cursor is None:
                break

    # --- Sub-entity methods ---

    async def get_category_options(self, category_id: str) -> builtins.list[GameCategoryOption]:
        raw_options = await self._client._require_raw().games.get_game_category_options(
            game_category_id=category_id
        )

        options_map = {}
        for option in raw_options:
            if option.field not in options_map:
                opt_obj = GameCategoryOption(
                    id=option.id,
                    type=option.type,
                    group_name=option.group,
                    slug=option.field,
                    possible_values=[],
                    category_id=category_id,
                )
                opt_obj._client = self._client
                options_map[option.field] = opt_obj

            option_object = options_map[option.field]

            if option.type is GameCategoryOptionTypes.SELECTOR:
                option_object.possible_values.append(
                    OptionValue(value=option.value, name=option.label, _option=option_object)
                )
            elif option.type is GameCategoryOptionTypes.RANGE:
                value_range = option.value_range_limit
                minimal_value = min(0, value_range.min or 0) if value_range else 0
                maximal_value = max(0, value_range.max or 0) if value_range else 0
                for i in range(minimal_value, maximal_value + 1):
                    option_object.possible_values.append(
                        OptionValue(value=str(i), name=str(i), _option=option_object)
                    )
            elif option.type is GameCategoryOptionTypes.SWITCH:
                option_object.possible_values.append(
                    OptionValue(value="false", name="No", _option=option_object)
                )
                option_object.possible_values.append(
                    OptionValue(value="true", name="Yes", _option=option_object)
                )

        return list(options_map.values())

    async def get_obtaining_types(
        self, category_id: str, *, cursor: str | None = None, limit: int = 24
    ) -> builtins.list[GameCategoryObtainingType]:
        result = []
        remain = limit
        current_cursor = cursor
        seen_cursors: set[str] = {cursor} if cursor is not None else set()

        while remain > 0:
            response = await self._client._require_raw().games.get_game_category_obtaining_types(
                game_category_id=category_id,
                cursor=current_cursor,
            )
            if response is None or not response.obtaining_types:
                break
            upcoming_cursor = next_cursor(response.page_info, seen_cursors)

            for schema in response.obtaining_types:
                obj = GameCategoryObtainingType(
                    id=schema.id,
                    name=schema.name,
                    description=schema.description or "",
                    category_id=category_id,
                )
                obj._client = self._client
                result.append(obj)
                if len(result) >= limit:
                    break

            if len(result) >= limit:
                break
            current_cursor = upcoming_cursor
            if current_cursor is None:
                break
            remain -= len(response.obtaining_types)

        return result[:limit]

    async def get_agreements(
        self,
        category_id: str,
        *,
        obtaining_type_id: str | None = None,
        cursor: str | None = None,
        limit: int = 24,
    ) -> builtins.list[GameCategoryAgreement]:
        result = []
        remain = limit
        current_cursor = cursor
        seen_cursors: set[str] = {cursor} if cursor is not None else set()
        user_id = self._client._require_me_id()

        while remain > 0:
            response = await self._client._require_raw().games.get_game_category_agreements(
                game_category_id=category_id,
                user_id=user_id,
                cursor=current_cursor,
                obtaining_type_id=obtaining_type_id,
            )
            if response is None or not response.agreements:
                break
            upcoming_cursor = next_cursor(response.page_info, seen_cursors)

            for schema in response.agreements:
                obj = GameCategoryAgreement(
                    id=schema.id,
                    description=schema.description or "",
                    type=schema.icon_type,
                    category_id=category_id,
                    obtaining_type_id=obtaining_type_id,
                )
                obj._client = self._client
                result.append(obj)
                if len(result) >= limit:
                    break

            if len(result) >= limit:
                break
            current_cursor = upcoming_cursor
            if current_cursor is None:
                break
            remain -= len(response.agreements)

        return result[:limit]

    async def accept_agreement(self, agreement_id: str) -> bool:
        resp = await self._client._require_raw().games.accept_game_category_agreement(
            agreement_id, self._client._require_me_id()
        )
        return resp is not None

    async def get_instructions(
        self,
        category_id: str,
        obtaining_type_id: str,
        *,
        cursor: str | None = None,
        limit: int = 24,
    ) -> builtins.list[GameCategoryInstruction]:
        result = []
        remain = limit
        current_cursor = cursor
        seen_cursors: set[str] = {cursor} if cursor is not None else set()

        while remain > 0:
            response = await self._client._require_raw().games.get_game_category_instructions(
                game_category_id=category_id,
                obtaining_type_id=obtaining_type_id,
                cursor=current_cursor,
            )
            if response is None or not response.instructions:
                break
            upcoming_cursor = next_cursor(response.page_info, seen_cursors)

            for schema in response.instructions:
                obj = GameCategoryInstruction(
                    id=schema.id,
                    text=schema.text,
                    category_id=category_id,
                    obtaining_type_id=obtaining_type_id,
                )
                obj._client = self._client
                result.append(obj)
                if len(result) >= limit:
                    break

            if len(result) >= limit:
                break
            current_cursor = upcoming_cursor
            if current_cursor is None:
                break
            remain -= len(response.instructions)

        return result[:limit]

    async def get_data_fields(
        self,
        category_id: str,
        obtaining_type_id: str,
        *,
        cursor: str | None = None,
        type: GameCategoryDataFieldTypes | None = None,
    ) -> builtins.list[GameCategoryDataField]:
        # Default to ITEM_DATA for seller flow (creating items)
        if type is None:
            type = GameCategoryDataFieldTypes.ITEM_DATA

        result = []
        current_cursor = cursor
        seen_cursors: set[str] = {cursor} if cursor is not None else set()

        while True:
            response = await self._client._require_raw().games.get_game_category_data_fields(
                game_category_id=category_id,
                obtaining_type_id=obtaining_type_id,
                cursor=current_cursor,
                type=type,
            )
            if response is None or not response.data_fields:
                break
            upcoming_cursor = next_cursor(response.page_info, seen_cursors)

            for schema in response.data_fields:
                obj = GameCategoryDataField(
                    id=schema.id,
                    type=schema.type,
                    input_type=schema.input_type,
                    name=schema.label,
                    required=schema.required,
                )
                result.append(obj)

            current_cursor = upcoming_cursor
            if current_cursor is None:
                break

        return result
