from __future__ import annotations

import re

from bs4 import BeautifulSoup

from ..core.constants import BOT_MARK, OLD_BOT_MARK
from ..core.utils import parse_currency, parse_price
from ..exceptions import RequestFailedError, UnauthorizedError
from ..schemas import OrderShortcut, OrderSide, OrderSnapshot, OrderStatuses, ReviewSnapshot
from ._bs4 import attr, attr_list

_SALES_HEADERS = frozenset({"мои продажи", "my sales", "мої продажі"})
_PURCHASE_HEADERS = frozenset({"мои покупки", "my purchases", "мої покупки"})


def _user_id(href: str | None) -> int:
    if not href or "/users/" not in href:
        return 0
    rest = href.split("/users/", 1)[1].strip("/")
    head = rest.split("/", 1)[0]
    return int(head) if head.isdigit() else 0


def _status(classes: list[str], text: str = "") -> OrderStatuses:
    lowered = (text or "").lower()
    if (
        "partially refunded" in lowered
        or ("частичн" in lowered and "возвра" in lowered)
        or ("частков" in lowered and "поверн" in lowered)
    ):
        return OrderStatuses.PARTIALLY_REFUNDED
    if lowered:
        statuses = {
            "paid": OrderStatuses.PAID,
            "оплачен": OrderStatuses.PAID,
            "оплачено": OrderStatuses.PAID,
            "сплачено": OrderStatuses.PAID,
            "closed": OrderStatuses.CLOSED,
            "закрыт": OrderStatuses.CLOSED,
            "закрыто": OrderStatuses.CLOSED,
            "закрито": OrderStatuses.CLOSED,
            "refunded": OrderStatuses.REFUNDED,
            "возврат": OrderStatuses.REFUNDED,
            "возвращено": OrderStatuses.REFUNDED,
            "повернено": OrderStatuses.REFUNDED,
            "unpaid": OrderStatuses.UNPAID,
            "не оплачен": OrderStatuses.UNPAID,
            "не оплачено": OrderStatuses.UNPAID,
            "не сплачено": OrderStatuses.UNPAID,
        }
        if lowered not in statuses:
            raise RequestFailedError(f"Unknown order status: {text}")
        return statuses[lowered]
    if "warning" in classes:
        return OrderStatuses.REFUNDED
    if "info" in classes:
        return OrderStatuses.PAID
    return OrderStatuses.CLOSED


def parse_order_list(html: str, *, side: OrderSide) -> tuple[str | None, list[OrderShortcut]]:
    soup = BeautifulSoup(html, "lxml")
    header = soup.select_one("h1.page-header")
    rows = soup.select("a.tc-item")
    if header is None and not rows:
        raise RequestFailedError("unexpected orders page structure", body=html)
    if header is not None:
        is_sale = side is OrderSide.SALE
        expected = _SALES_HEADERS if is_sale else _PURCHASE_HEADERS
        first = next(header.stripped_strings, "")
        if first.lower() not in expected:
            label = "sales" if is_sale else "purchases"
            raise UnauthorizedError(f"{label} page unauthorized", body=html)
    cursor_node = soup.select_one("input[name=continue]")
    cursor = attr(cursor_node, "value") or None
    orders: list[OrderShortcut] = []
    for row in rows:
        order_node = row.select_one("div.tc-order")
        order_id = (order_node.get_text(strip=True) if order_node is not None else "").lstrip("#")
        if not re.fullmatch(r"[A-Z0-9]{8}", order_id):
            raise RequestFailedError("Unexpected or missing order ID in orders page", body=html)
        desc_node = row.select_one("div.order-desc div")
        price_node = row.select_one("div.tc-price")
        price, currency = parse_price(price_node.get_text(" ", strip=True) if price_node else "")
        user = row.select_one("div.media-user-name span")
        sub = row.select_one("div.text-muted")
        status_node = row.select_one(".tc-status")
        status_text = status_node.get_text(" ", strip=True) if status_node is not None else ""
        orders.append(
            OrderShortcut(
                id=order_id,
                status=_status(attr_list(row, "class"), status_text),
                side=side,
                description=desc_node.get_text(" ", strip=True) if desc_node is not None else "",
                price=price,
                currency=currency,
                buyer_username=user.get_text(" ", strip=True) if user is not None else "",
                buyer_id=_user_id(attr(user, "data-href") or None),
                subcategory_name=sub.get_text(" ", strip=True) if sub is not None else None,
                html=str(row),
            )
        )
    return cursor, orders


def _map_status(status: str) -> OrderStatuses:
    lowered = (status or "").lower()
    if lowered == "paid":
        return OrderStatuses.PAID
    if lowered == "closed":
        return OrderStatuses.CLOSED
    if lowered == "refunded":
        return OrderStatuses.REFUNDED
    if "partial" in lowered:
        return OrderStatuses.PARTIALLY_REFUNDED
    if lowered == "unpaid":
        return OrderStatuses.UNPAID
    raise RequestFailedError(f"Unknown order API status: {status}")


def _marked(text: str | None) -> bool:
    return bool(text and (text.endswith(BOT_MARK) or text.endswith(OLD_BOT_MARK)))


def _chat_id(value, node_id=None) -> int | None:
    if isinstance(node_id, int):
        return node_id
    if isinstance(node_id, str) and node_id.isdigit():
        return int(node_id)
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return None


def parse_order_api(data: dict) -> OrderSnapshot:
    order_id = str(data["order_uid"])
    buyer = data.get("buyer") or {}
    seller = data.get("seller") or {}
    chat = data.get("chat") or {}
    review_raw = data.get("review")
    review = None
    if isinstance(review_raw, dict) and (
        review_raw.get("text") or review_raw.get("rating") or review_raw.get("reply")
    ):
        text = review_raw.get("text") or None
        reply = review_raw.get("reply") or None
        review = ReviewSnapshot(
            stars=review_raw.get("rating"),
            text=text,
            reply=reply,
            order_id=order_id,
            author=buyer.get("name"),
            author_id=buyer.get("user_id"),
            by_bot=_marked(text),
            reply_by_bot=_marked(reply),
        )
    type_data = data.get("type_data") or {}
    amount = None
    if type_data.get("amount") not in (None, ""):
        amount_float = float(type_data["amount"])
        if int(amount_float) == amount_float:
            amount = int(amount_float)
    section = data.get("section") or {}
    node = type_data.get("node") or {}
    buyer_id = buyer.get("user_id")
    seller_id = seller.get("user_id")
    return OrderSnapshot(
        id=order_id,
        status=_map_status(str(data.get("status") or "")),
        side=OrderSide.SALE,
        description=_offer_title(type_data.get("fields")),
        price=float(data.get("amount") or 0),
        currency=parse_currency(str(data.get("currency") or "")),
        buyer_username=str(buyer.get("name") or ""),
        buyer_id=int(buyer_id or 0),
        subcategory_name=node.get("name") or section.get("name") or section.get("title"),
        html="",
        chat_id=_chat_id(chat.get("node_name"), chat.get("node_id")),
        amount=amount,
        review=review,
        seller_username=seller.get("name"),
        seller_id=int(seller_id) if seller_id is not None else None,
    )


def _offer_title(fields) -> str:
    if not isinstance(fields, dict):
        return ""
    for item in fields.values():
        if not isinstance(item, dict):
            continue
        value = item.get("value")
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""
