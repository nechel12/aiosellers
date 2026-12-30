"""Offline endpoint contract tests for all eight GGsel V2 options operations."""

from unittest.mock import AsyncMock, Mock

import pytest
from pydantic import ValidationError

from aiosellers.ggsel.v2.options import (
    OptionInput,
    OptionsAPI,
    VariantInput,
    VisibilityInput,
)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def client():
    transport = Mock()
    transport.request = AsyncMock()
    return OptionsAPI(transport), transport.request


@pytest.mark.anyio
async def test_list_options(client):
    api, request = client
    request.return_value = {
        "data": [
            {
                "id": 7,
                "status": "active",
                "type": "radio_button",
                "title_ru": "Регион",
                "title_en": None,
                "variants": [{"id": 3, "price": 0.0, "future_variant_field": "x"}],
                "future_field": True,
            }
        ],
        "pagination": {"page": 1, "limit": 50, "has_next_page": False, "has_previous_page": False},
    }
    result = await api.list(42)
    request.assert_awaited_once_with("GET", "offers/42/options")
    assert result.data[0].id == 7
    assert result.data[0].variants[0].id == 3
    assert result.data[0].model_extra == {"future_field": True}
    assert result.data[0].variants[0].model_extra == {"future_variant_field": "x"}
    assert result.data[0].title_en is None
    assert result.pagination.has_next_page is False


@pytest.mark.anyio
async def test_view_option(client):
    api, request = client
    request.return_value = {
        "data": {
            "id": 7,
            "status": "archived",
            "type": "radio_button",
            "variants": [{"id": 3, "in_stock_products_count": 2, "sold_products_count": 10}],
        }
    }
    option = await api.get(42, 7)
    assert option.status == "archived"
    assert option.variants[0].sold_products_count == 10
    request.assert_awaited_once_with("GET", "offers/42/options/7")


@pytest.mark.anyio
async def test_create_many_options_preserves_omitted_and_explicit_null(client):
    api, request = client
    request.return_value = {"data": [{"id": 7, "type": "text"}, {"id": 8, "type": "text"}]}
    items = [
        OptionInput(type="text", title_ru="Название", comment_en=None),
        {"id": 7, "is_required": False, "position": 0},
    ]
    result = await api.create_many(42, items)
    assert [option.id for option in result] == [7, 8]
    request.assert_awaited_once_with(
        "POST",
        "offers/42/options",
        json_body={
            "options": [
                {"type": "text", "title_ru": "Название", "comment_en": None},
                {"id": 7, "is_required": False, "position": 0},
            ]
        },
    )


@pytest.mark.anyio
async def test_batch_options_visibility(client):
    api, request = client
    request.return_value = {"data": [{"id": 7, "status": "hidden"}]}
    result = await api.batch_update_visibility(42, [VisibilityInput(id=7, status="hidden")])
    assert result[0].status == "hidden"
    request.assert_awaited_once_with(
        "PATCH",
        "offers/42/options/batch_visibility",
        json_body={"options": [{"id": 7, "status": "hidden"}]},
    )


@pytest.mark.anyio
async def test_archive_options(client):
    api, request = client
    request.return_value = {"success": True}
    result = await api.archive(42, option_ids=[7, 8])
    assert result.success is True and result.job_id is None
    request.assert_awaited_once_with(
        "DELETE", "offers/42/options", json_body={"option_ids": [7, 8]}
    )
    request.reset_mock()
    request.return_value = {"success": True, "job_id": "job-1"}
    result = await api.archive(42, delete_all="true")
    assert result.job_id == "job-1"
    request.assert_awaited_once_with(
        "DELETE", "offers/42/options", json_body={"delete_all": "true"}
    )


@pytest.mark.anyio
async def test_create_or_update_variants(client):
    api, request = client
    request.return_value = {"data": [{"id": 3, "price": 0}, {"id": 4, "price": 12.5}]}
    variants = [
        VariantInput(id=3, price=0, is_default=False),
        {"title_en": "Another", "price": 12.5, "discount_type": "fixed", "impact_type": "increase"},
    ]
    result = await api.create_or_update_variants(42, 7, variants)
    assert [variant.id for variant in result] == [3, 4]
    request.assert_awaited_once_with(
        "POST",
        "offers/42/options/7/variants",
        json_body={
            "variants": [
                {"id": 3, "price": 0, "is_default": False},
                {
                    "title_en": "Another",
                    "price": 12.5,
                    "discount_type": "fixed",
                    "impact_type": "increase",
                },
            ]
        },
    )


@pytest.mark.anyio
async def test_archive_variants(client):
    api, request = client
    request.return_value = {"success": True, "job_id": "job-2"}
    result = await api.archive_variants(42, 7, option_variant_ids=[3], delete_all="false")
    assert result.job_id == "job-2"
    request.assert_awaited_once_with(
        "DELETE",
        "offers/42/options/7/variants",
        json_body={"option_variant_ids": [3], "delete_all": "false"},
    )


@pytest.mark.anyio
async def test_batch_variants_visibility(client):
    api, request = client
    request.return_value = {"data": [{"id": 3, "status": "active"}]}
    result = await api.batch_update_variants_visibility(42, 7, [{"id": 3, "status": "active"}])
    assert result[0].status == "active"
    request.assert_awaited_once_with(
        "PATCH",
        "offers/42/options/7/variants/batch_visibility",
        json_body={"variants": [{"id": 3, "status": "active"}]},
    )


@pytest.mark.anyio
@pytest.mark.parametrize("bad_id", [0, -1, True, False, "42", 1.0, None])
async def test_invalid_path_ids_never_reach_transport(client, bad_id):
    api, request = client
    with pytest.raises(ValueError):
        await api.list(bad_id)
    with pytest.raises(ValueError):
        await api.get(42, bad_id)
    with pytest.raises(ValueError):
        await api.archive_variants(42, bad_id, delete_all="true")
    request.assert_not_awaited()


@pytest.mark.anyio
async def test_invalid_bodies_never_reach_transport(client):
    api, request = client
    for bad in ({"type": "unknown"}, {"title_ru": None}, {"is_required": 1}, {"id": True}):
        with pytest.raises(ValidationError):
            await api.create_many(42, [bad])
    for bad in ({"price": None}, {"price": float("nan")}, {"id": False}, {"impact_type": "other"}):
        with pytest.raises(ValidationError):
            await api.create_or_update_variants(42, 7, [bad])
    for bad in ({"status": "hidden"}, {"id": 7}, {"id": 7, "status": "archived"}):
        with pytest.raises(ValidationError):
            await api.batch_update_visibility(42, [bad])
    with pytest.raises(ValueError):
        await api.archive(42, delete_all=True)
    with pytest.raises(ValueError):
        await api.archive_variants(42, 7, option_variant_ids=[True])
    for binary_ids in (bytearray(b"1"), memoryview(b"1")):
        with pytest.raises(ValueError):
            await api.archive(42, option_ids=binary_ids)
        with pytest.raises(ValueError):
            await api.archive_variants(42, 7, option_variant_ids=binary_ids)
    request.assert_not_awaited()


@pytest.mark.anyio
async def test_mutations_reject_unknown_fields_and_nonpositive_ids(client):
    api, request = client
    for bad in (
        {"id": 0, "title_ru": "text"},
        {"id": -1},
        {"variants": []},
        {"output_only_field": True},
    ):
        with pytest.raises(ValidationError):
            await api.create_many(42, [bad])
    for bad in (
        {"id": 0},
        {"id": -9},
        {"default": True},  # Examples conflict with the formal is_default schema.
        {"sold_products_count": 0},
    ):
        with pytest.raises(ValidationError):
            await api.create_or_update_variants(42, 7, [bad])
    for bad in (
        {"id": 0, "status": "active"},
        {"id": -1, "status": "hidden"},
        {"id": 7, "status": "active", "title_ru": "unrequested edit"},
    ):
        with pytest.raises(ValidationError):
            await api.batch_update_visibility(42, [bad])
        with pytest.raises(ValidationError):
            await api.batch_update_variants_visibility(42, 7, [bad])
    request.assert_not_awaited()


@pytest.mark.anyio
async def test_mutable_input_models_revalidated_before_transport(client):
    api, request = client
    option = OptionInput(type="text")
    option.id = 0
    with pytest.raises(ValidationError):
        await api.create_many(42, [option])
    variant = VariantInput(price=1)
    variant.id = -1
    with pytest.raises(ValidationError):
        await api.create_or_update_variants(42, 7, [variant])
    visibility = VisibilityInput(id=1, status="active")
    visibility.id = 0
    with pytest.raises(ValidationError):
        await api.batch_update_visibility(42, [visibility])
    request.assert_not_awaited()


@pytest.mark.anyio
async def test_missing_data_or_job_acknowledgement_is_invalid(client):
    api, request = client
    request.return_value = {}
    with pytest.raises(ValidationError):
        await api.get(42, 7)
    with pytest.raises(ValidationError):
        await api.create_many(42, [OptionInput(type="text")])
    request.return_value = {"data": [{}]}
    with pytest.raises(ValidationError):
        await api.create_many(42, [OptionInput(type="text")])
    for payload in (
        {"success": True},
        {"success": False, "job_id": "job-1"},
        {"success": True, "job_id": ""},
    ):
        request.return_value = payload
        with pytest.raises(ValidationError):
            await api.archive_variants(42, 7, delete_all="true")
