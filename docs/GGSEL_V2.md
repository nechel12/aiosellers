# GGsel Seller API V2

[Official V2 API reference](https://seller.ggsel.com/docs/v2/seller-api-v-2).
The V2 client is separate from the existing V1 client. It uses the seller
API key in the `Authorization` header, with no ApiLogin or token query.
The key needs the appropriate V2 permissions.

## Read-only quick start

Set `GGSEL_V2_API_KEY` in your environment (or `GGSEL_API_KEY` if one key
has the permissions you need). Do not commit credentials.

```python
import asyncio
from aiosellers import GGselV2

async def main():
    async with GGselV2() as client:
        page = await client.offers.list(page=1, limit=5)
        for offer in page.data:
            print(offer.id, offer.title_ru, offer.status)

asyncio.run(main())
```

`GGselV2("key")` or `GGselV2(GGselV2Config(...))` also work. The config
accepts `api_key`, `base_url` (trusted HTTPS only), `request_timeout`,
`locale` (default `ru`), `user_agent` and an explicit `proxy`. There is
no seller ID requirement. Instantiation and `start()` do not make a
request; actual authorization is checked by the server on the first API call.

To use both versions, retain the established V1 namespace:

```python
from aiosellers import GGsel, GGselClientConfig

async def main():
    async with GGsel(GGselClientConfig()) as client:
        balance = await client.account.balance()        # V1
        page = await client.v2.offers.list(limit=5)      # V2
```

Use `GGselClientConfig(v2_api_key=...)` for a separate V2 credential when
configuring individual accounts. Otherwise an explicitly configured
`api_key` is reused for V2 authorization. Only clients without either
explicit key fall back to `GGSEL_V2_API_KEY` or `GGSEL_API_KEY`, in that
order. A global environment variable must not silently override an
explicit key for a different seller.
Closing the V1 context also closes the independent V2 transport. V2-only
keys must use `GGselV2`, since starting `GGsel` still authenticates V1.
The existing V1 event listener, `SellerHub` and `SellerSession` retain their
meaning; V2 chat methods are explicit calls rather than a new event listener.

## Endpoints

All 47 operation pages under the official V2 documentation were mapped to
the following methods (references retrieved 2026-12-30). Paths are relative
to `/api_sellers/v2/`. The method names below apply equally to a standalone
V2 client or to `GGsel(...).v2`. This is coverage of the documented
operations, not a claim that every possible real-world response was tested.

| Method | HTTP API path | Documented success |
|---|---|---|
| `offers.list()` | [GET](https://seller.ggsel.com/docs/v2/list-offers) `offers` | 200 |
| `offers.create()` | [POST](https://seller.ggsel.com/docs/v2/create-offer) `offers` | 200 |
| `offers.get()` | [GET](https://seller.ggsel.com/docs/v2/get-offer) `offers/{id}` | 200 |
| `offers.patch()` | [PATCH](https://seller.ggsel.com/docs/v2/patch-offer) `offers/{id}` | 200 |
| `offers.batch_activate()` | [POST](https://seller.ggsel.com/docs/v2/batch-activate-offers) `offers/batch_activate` | 200 |
| `offers.batch_pause()` | [POST](https://seller.ggsel.com/docs/v2/batch-pause-offers) `offers/batch_pause` | 200 |
| `offers.batch_delete()` | [POST](https://seller.ggsel.com/docs/v2/batch-delete-offers) `offers/batch_delete` | 200 |
| `inventory.list_products()` | [GET](https://seller.ggsel.com/docs/v2/list-products) `offers/{offer_id}/products` | 200 |
| `inventory.create_products()` | [POST](https://seller.ggsel.com/docs/v2/create-products) `offers/{offer_id}/products` | 204 |
| `inventory.archive_products()` | [DELETE](https://seller.ggsel.com/docs/v2/archive-products) `offers/{offer_id}/products` | 200 |
| `inventory.list_splitted_products()` | [GET](https://seller.ggsel.com/docs/v2/list-splitted-products) `offers/{offer_id}/variants/{variant_id}/splitted_products` | 200 |
| `inventory.create_splitted_products()` | [POST](https://seller.ggsel.com/docs/v2/create-splitted-products) `offers/{offer_id}/variants/{variant_id}/splitted_products` | 204 |
| `inventory.archive_splitted_products()` | [DELETE](https://seller.ggsel.com/docs/v2/archive-splitted-products) `offers/{offer_id}/variants/{variant_id}/splitted_products` | 200 |
| `options.list()` | [GET](https://seller.ggsel.com/docs/v2/list-offer-options-visible-to-seller) `offers/{offer_id}/options` | 200 |
| `options.get()` | [GET](https://seller.ggsel.com/docs/v2/view-option) `offers/{offer_id}/options/{id}` | 200 |
| `options.create_many()` | [POST](https://seller.ggsel.com/docs/v2/create-many) `offers/{offer_id}/options` | 200 |
| `options.batch_update_visibility()` | [PATCH](https://seller.ggsel.com/docs/v2/batch-update-options-visibility) `offers/{offer_id}/options/batch_visibility` | 200 |
| `options.archive()` | [DELETE](https://seller.ggsel.com/docs/v2/archive-options) `offers/{offer_id}/options` | 200 |
| `options.create_or_update_variants()` | [POST](https://seller.ggsel.com/docs/v2/create-or-update-variants) `offers/{offer_id}/options/{option_id}/variants` | 200 |
| `options.archive_variants()` | [DELETE](https://seller.ggsel.com/docs/v2/archive-option-variants-asynchronously) `offers/{offer_id}/options/{option_id}/variants` | 200 |
| `options.batch_update_variants_visibility()` | [PATCH](https://seller.ggsel.com/docs/v2/batch-update-variants-visibility) `offers/{offer_id}/options/{option_id}/variants/batch_visibility` | 200 |
| `categories.list()` | [GET](https://seller.ggsel.com/docs/v2/list-of-categories) `categories` | 200 |
| `categories.search()` | [GET](https://seller.ggsel.com/docs/v2/search-categories) `categories/search` | 200 |
| `jobs.get()` | [GET](https://seller.ggsel.com/docs/v2/get-async-job-result) `async_job_results/{job_id}` | 200 |
| `chats.list()` | [GET](https://seller.ggsel.com/docs/v2/list-chats) `chats` | 200 |
| `chats.list_system()` | [GET](https://seller.ggsel.com/docs/v2/list-system-chats) `chats/system` | 200 |
| `chats.list_messages()` | [GET](https://seller.ggsel.com/docs/v2/list-chat-messages) `chats/{chat_id}/messages` | 200 |
| `chats.send_message()` | [POST](https://seller.ggsel.com/docs/v2/send-chat-message) `chats/{chat_id}/messages` | 201 |
| `chats.mark_as_read()` | [POST](https://seller.ggsel.com/docs/v2/mark-chat-as-read) `chats/{id}/read` | 200 |
| `pre_purchase_chats.list()` | [GET](https://seller.ggsel.com/docs/v2/list-pre-purchase-chats) `anonymous_chats` | 200 |
| `pre_purchase_chats.get()` | [GET](https://seller.ggsel.com/docs/v2/show-pre-purchase-chat) `anonymous_chats/{id}` | 200 |
| `pre_purchase_chats.list_messages()` | [GET](https://seller.ggsel.com/docs/v2/read-pre-purchase-chat-history) `anonymous_chats/{anonymous_chat_id}/messages` | 200 |
| `pre_purchase_chats.send_message()` | [POST](https://seller.ggsel.com/docs/v2/send-pre-purchase-chat-message) `anonymous_chats/{anonymous_chat_id}/messages` | 200/201 |
| `pre_purchase_chats.mark_as_read()` | [POST](https://seller.ggsel.com/docs/v2/mark-pre-purchase-chat-read) `anonymous_chats/{id}/read` | 200 |
| `pre_purchase_chats.stop()` | [POST](https://seller.ggsel.com/docs/v2/stop-pre-purchase-chat) `anonymous_chats/{id}/stop` | 200 |
| `advertising.list_bids()` | [GET](https://seller.ggsel.com/docs/v2/list-advertising-bids) `advertising/bids` | 200 |
| `advertising.create_bids()` | [POST](https://seller.ggsel.com/docs/v2/create-advertising-bids) `advertising/bids` | 201 |
| `advertising.calculate_bid_costs()` | [POST](https://seller.ggsel.com/docs/v2/calculate-advertising-bid-costs) `advertising/bid_cost_calculations` | 200 |
| `advertising.list_templates()` | [GET](https://seller.ggsel.com/docs/v2/list-advertising-templates) `advertising/templates` | 200 |
| `advertising.create_template()` | [POST](https://seller.ggsel.com/docs/v2/create-advertising-template) `advertising/templates` | 201 |
| `advertising.get_template()` | [GET](https://seller.ggsel.com/docs/v2/get-advertising-template) `advertising/templates/{id}` | 200 |
| `advertising.rename_template()` | [PATCH](https://seller.ggsel.com/docs/v2/rename-advertising-template) `advertising/templates/{id}` | 200 |
| `advertising.delete_templates()` | [DELETE](https://seller.ggsel.com/docs/v2/delete-advertising-templates) `advertising/templates` | 200 |
| `advertising.list_template_items()` | [GET](https://seller.ggsel.com/docs/v2/list-advertising-template-items) `advertising/templates/{template_id}/items` | 200 |
| `advertising.add_offers()` | [POST](https://seller.ggsel.com/docs/v2/add-offers-to-an-advertising-template) `advertising/templates/{template_id}/items` | 200 |
| `advertising.update_bids()` | [PUT](https://seller.ggsel.com/docs/v2/update-bids-in-an-advertising-template) `advertising/templates/{template_id}/items` | 200 |
| `advertising.remove_offers()` | [DELETE](https://seller.ggsel.com/docs/v2/remove-offers-from-an-advertising-template) `advertising/templates/{template_id}/items` | 200 |

## Pagination, IDs and write confirmation

- Offers, categories and advertising lists expose documented page/limit
  arguments and return a page with `data` and `pagination`. Use the
  `has_next_page` flag rather than assuming deprecated totals are exact.
  Inventory and options list responses contain pagination metadata, but
  their operation descriptions do not specify page/limit query parameters.
  The corresponding methods intentionally do not invent those parameters.
- Chat lists use cursor filters rather than page numbers; pass the current
  `next_filter.last_message_at_from` and `next_filter.after_id` into the
  next call. `pagination.resume_cursor(previous)` preserves the old cursor
  if a response has no next cursor. Message history uses before/after IDs
  and explicit older/newer flags. There is no automatic V2 event stream or
  persistent V2 checkpoint yet. Filtering buyer chats by offer IDs or buyer
  email is limited to the latest 1,000 matching orders, according to the
  official documentation; older chats may be omitted even with new messages.
- V2 offers, stocked products (individual fulfillment entries), options,
  variants and asynchronous jobs are different resources. The documentation
  describes some chat and advertising offer IDs as public GGsel goods IDs,
  whereas the offer list describes its ID as a merchant-system product ID.
  Use the identifier specified by each operation; the client does not assume
  they are interchangeable. The category API explicitly documents category
  IDs as compatible with V1.
- Bulk offer changes and inventory/variant archives can return a job ID.
  `await client.jobs.get(job_id)` retrieves the job status and its result;
  a successful enqueue does not mean the changes have finished. The
  options archive operation may omit acknowledgement fields; inspect the
  returned `success` and `job_id` rather than assuming completion.
- Archiving product/option/variant records requires specific IDs or an
  explicit `delete_all="true"` (a string per the API). The client rejects
  ambiguous empty and mixed-target deletes.
- Offer PATCH requests keep unspecified fields unchanged and preserve an
  explicitly supplied null where the API permits it. The official create
  examples omit `instructions_ru/en` despite their required annotations;
  the wrapper allows omission. The PATCH examples are partial updates.
  Follow actual server validation if a documented example and schema differ.
- Option and variant mutations accept only documented writable fields
  and positive IDs. The official variant update schema uses the
  `variants` wrapper and `is_default`, although its examples use
  `options` and `default`. The client follows the schema and rejects
  the contradictory field spelling rather than silently sending it.
- Standard chat sends accept the optional documented `Idempotency-Key`
  header. Pre-purchase sends require a caller-supplied UUIDv4 `input_id` and
  accept the documented 200 replay or 201 new response. The transport does
  not retry sends automatically. Reuse an identifier only for explicit
  reconciliation/retry of the *same* message.
- Advertising cost calculation is a separate operation. `create_bids()` can
  spend money; invoke it only after confirming the offer/template, amount and
  period. Explicit paid offer IDs must form a sequence without duplicates.
  Template updates preserve per-offer results such as skipped items and
  partial errors.

## Errors and security

V2 uses an isolated httpx client, HTTPS verification, no automatic redirects
and no implicit system-proxy discovery. Only GET operations retry transient
failures, for a bounded number of attempts. Mutations never retry
automatically. Catch platform `UnauthorizedError` / `RateLimitedError` /
`TransientRequestError`, or `V2RequestError` (including status and safe
error codes). `V2UncertainWriteError` and `V2ResponseError` can mean a
write was attempted but its result was not confirmed. Resolve uncertainty
against the API before attempting it again. Schema validation can also
fail if the server responds with an unexpected format; absence of a parsed
receipt is not proof that a write did not happen.

Stock values and chat contents are sensitive. Avoid logging whole API
responses or Pydantic validation details. HTTPX request logs can include
query parameters (including buyer email); restrict those logs appropriately.
V2 models preserve unknown response fields for forward compatibility; do not
assume those fields contain no private data.

Real credentials, purchases, advertising spend, stock changes and messages
were not used to test this integration. The published contracts and
synthetic HTTP responses were used instead.

## Кратко по-русски

- Для ключа только V2 используйте `GGselV2()`; задайте
  `GGSEL_V2_API_KEY`. Идентификатор продавца и вход через V1 не нужны.
  Для совместной работы доступны прежний `GGsel()` и его `client.v2`.
  При нескольких аккаунтах задавайте `v2_api_key` отдельно для каждого.
  Если он не указан, используется явно заданный `api_key`; переменные
  окружения применяются только при отсутствии обоих явных ключей.
- Таблица выше перечисляет 47 операций, описанных в официальной V2
  документации. Товары V1 (`client.products`) и складские записи V2
  (`client.v2.inventory`) не следует путать. В чатах и рекламе API может
  требовать публичный ID товара, а не идентификатор из списка предложений.
- Для списка чатов V2 сохраняйте курсор из `pagination.next_filter` и
  передавайте его поля в следующий запрос. Если курсор отсутствует,
  `resume_cursor(previous)` возвращает прежний. Автоматический слушатель
  V1 остался без изменений.
- Успешная постановка задачи в очередь не подтверждает её выполнение.
  Проверяйте результат через `jobs.get(job_id)`. Архивировать все записи
  можно только явно указав строку `delete_all="true"`; не совмещайте её
  со списком ID.
- Рекламный метод `create_bids()` может расходовать деньги; оценка стоимости
  выполняется отдельно. Отправка сообщений и другие изменения запускаются
  только явным вызовом. Автоматических повторов операций записи нет.
- По умолчанию тесты не обращаются к площадке. Проверки выполнены на основе
  официальных схем и подставных HTTP-ответов; реальное поведение сервера и
  работа разрешений ключа ещё требуют отдельной проверки.
