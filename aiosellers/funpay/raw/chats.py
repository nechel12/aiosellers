from __future__ import annotations

import asyncio
import json
from typing import Any, Literal
from weakref import WeakValueDictionary

from bs4 import BeautifulSoup

from ..exceptions import (
    ImageUploadError,
    MessageDeliveryUncertainError,
    MessageNotDeliveredError,
    RequestFailedError,
)
from ..parsers.chats import parse_history
from ..transport.tls import response_json, response_text
from .base import RawBase


def _error_message(response) -> str | None:
    try:
        body = response_json(response)
    except Exception:
        return None
    if isinstance(body, dict):
        msg = body.get("msg") or body.get("error")
        return str(msg) if msg else None
    return None


class RawChats(RawBase):
    def __init__(self, transport) -> None:
        super().__init__(transport)
        self._send_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()

    async def history(self, chat_id: int | str, last_message_id: int, *, retry: bool = True):
        async def run():
            response = await self.transport.request(
                "GET",
                f"chat/history?node={chat_id}&last_message={last_message_id}",
                headers={"x-requested-with": "XMLHttpRequest"},
            )
            data = response_json(response)
            chat = data.get("chat") if isinstance(data, dict) else None
            if not isinstance(chat, dict) or not isinstance(chat.get("messages"), list):
                raise RequestFailedError(
                    "Invalid chat history response", body=response_text(response)
                )
            messages = chat["messages"]
            if not messages:
                return []
            node = chat.get("node") or {}
            name = str(node.get("name") or "")
            interlocutor = None
            if name.startswith("users-"):
                ids = [int(part) for part in name.split("-")[1:] if part.isdigit()]
                me = self.transport.account_id
                others = [item for item in ids if item != me]
                interlocutor = others[0] if others else None
            return parse_history(
                messages,
                chat_id,
                self_id=self.transport.account_id or 0,
                self_username=self.transport.username,
                interlocutor_id=interlocutor,
                interlocutor_name=None,
            )

        return await self._call(run, retry=retry)

    async def page(self, chat_id: int | str, *, retry: bool = True) -> str:
        async def run():
            response = await self.transport.request("GET", f"chat/?node={chat_id}")
            html = response_text(response)
            soup = BeautifulSoup(html, "lxml")
            header = soup.find("h1")
            header_text = header.get_text(strip=True) if header is not None else ""
            if header_text in {"Чат", "Chat"} and soup.select_one("a.contact-item") is None:
                raise RequestFailedError("chat not found", body=html)
            return html

        return await self._call(run, retry=retry)

    async def send(
        self,
        chat_id: int | str,
        text: str | None,
        image_id: int | None,
        leave_as_unread: bool,
    ):
        if leave_as_unread:
            raise ValueError("FunPay does not support leaving a sent message as unread")
        request: dict[str, Any] = {
            "action": "chat_message",
            "data": {"node": chat_id, "last_message": -1, "content": text or ""},
        }
        if image_id is not None:
            request["data"]["content"] = ""
            request["data"]["image_id"] = image_id
        elif text:
            request["data"]["content"] = f"{self.bot_mark}{text}"

        lock = self._send_locks.setdefault(str(chat_id), asyncio.Lock())

        # Retry only the read-only preflight and reconciliation. Once the write
        # has been attempted, any ambiguous transport/confirmation failure must
        # never cause it to be issued again.
        async with lock:
            before = await self._call(lambda: self._node_message_id(chat_id))
            if before is None:
                raise RequestFailedError("Cannot establish chat watermark before sending")
            try:
                payload = await self.transport.request(
                    "POST",
                    "runner/",
                    data={
                        "objects": json.dumps([]),
                        "request": json.dumps(request),
                    },
                    headers={"content-type": "application/x-www-form-urlencoded; charset=UTF-8"},
                )
                data = response_json(payload)
            except Exception as exc:
                raise MessageDeliveryUncertainError(
                    "Message delivery is uncertain; reconcile before resending", chat_id
                ) from exc
            resp = data.get("response") if isinstance(data, dict) else None
            if isinstance(resp, dict) and resp.get("error"):
                raise MessageNotDeliveredError(str(resp["error"]), chat_id)
            try:
                found = self._sent_message(data, chat_id, before, text, image_id)
                if found is None:
                    found = await self._retry(
                        lambda: self._message_after(chat_id, before, text, image_id)
                    )
            except Exception as exc:
                raise MessageDeliveryUncertainError(
                    "Message confirmation failed; reconcile before resending", chat_id
                ) from exc
            if found is None:
                raise MessageDeliveryUncertainError(
                    "No unambiguous sent message found; reconcile before resending", chat_id
                )
            return found

    async def _node_message_id(self, chat_id: int | str) -> int | None:
        account_id = self.transport.account_id
        if not account_id:
            return None
        from ..core.utils import random_tag
        from ..parsers.chats import parse_bookmarks
        from .account import RawAccount

        payload = await RawAccount(self.transport).runner_poll(
            [{"type": "chat_bookmarks", "id": account_id, "tag": random_tag(), "data": False}]
        )
        html = None
        for obj in payload.get("objects") or []:
            if obj.get("type") != "chat_bookmarks":
                continue
            data = obj.get("data")
            candidate = data.get("html") if isinstance(data, dict) else (data or "")
            if isinstance(candidate, str):
                html = candidate
            break
        if not isinstance(html, str) or not str(chat_id).isdigit():
            # Named chats may not have a numeric bookmark yet. Use a valid
            # latest history page rather than pretending that it has no history.
            history = await self.history(chat_id, 9999999999999999999, retry=False)
            return max((item.id for item in history), default=0)
        wanted = int(chat_id)
        for shortcut in parse_bookmarks(html, self_id=account_id):
            if shortcut.id == wanted:
                return shortcut.node_message_id
        history = await self.history(chat_id, 9999999999999999999, retry=False)
        return max((item.id for item in history), default=0)

    def _matching_sent(
        self,
        messages,
        before: int | None,
        text: str | None,
        image_id: int | None,
    ):
        """Return a unique, own message newer than the preflight watermark."""
        own_id = self.transport.account_id
        if not own_id or before is None:
            return None
        matches = {}
        for item in messages:
            if item.author_id != own_id or item.id <= (before or 0):
                continue
            if image_id is None:
                if item.image_link is not None or item.text != (text or "").strip():
                    continue
            else:
                if not item.image_link:
                    continue
                # A different manual image may appear in the same runner
                # response. Require the exact uploaded file ID; without it
                # delivery is uncertain rather than a false confirmation.
                if getattr(item, "image_id", None) != image_id:
                    continue
            matches[item.id] = item
        if len(matches) > 1:
            raise MessageDeliveryUncertainError(
                "Multiple matching own messages; reconcile before resending",
                next(iter(matches.values())).chat_id,
            )
        return next(iter(matches.values()), None)

    async def _message_after(
        self, chat_id: int | str, before: int | None, text: str | None, image_id: int | None
    ):
        if before is None:
            return None
        node = await self._node_message_id(chat_id)
        if node is None or node <= before:
            return None
        history = await self.history(chat_id, node + 1, retry=False)
        return self._matching_sent(history, before, text, image_id)

    def _sent_message(
        self,
        payload: dict,
        chat_id: int | str,
        before: int | None,
        text: str | None,
        image_id: int | None,
    ):
        resp = payload.get("response") if isinstance(payload, dict) else None
        if not isinstance(resp, dict) or resp.get("error"):
            return None
        # A direct runner object still needs a preflight watermark to exclude
        # stale messages; the response may contain more than the sent message.
        parsed = []
        for obj in payload.get("objects") or []:
            if obj.get("type") != "chat_node":
                continue
            data = obj.get("data") or {}
            node = data.get("node") or {}
            idents = {node.get("id"), node.get("name"), obj.get("id")}
            if chat_id not in idents and str(chat_id) not in {str(item) for item in idents}:
                continue
            parsed.extend(
                parse_history(
                    data.get("messages") or [],
                    chat_id,
                    self_id=self.transport.account_id or 0,
                    self_username=self.transport.username,
                    interlocutor_id=None,
                    interlocutor_name=None,
                )
            )
        return self._matching_sent(parsed, before, text, image_id)

    async def upload(
        self,
        kind: Literal["chat", "offer"],
        content: bytes,
        filename: str,
        content_type: str,
    ) -> int:
        path = "file/addChatImage" if kind == "chat" else "file/addOfferImage"

        async def run():
            response = await self.transport.upload(path, filename, content, content_type)
            status = getattr(response, "status_code", None)
            text = response_text(response)
            if status == 400:
                raise ImageUploadError(_error_message(response), status_code=400, body=text)
            try:
                data = response_json(response)
            except Exception as exc:
                raise ImageUploadError(
                    _error_message(response), status_code=status, body=text
                ) from exc
            if not isinstance(data, dict) or "fileId" not in data:
                raise ImageUploadError(_error_message(response), status_code=status, body=text)
            return int(data["fileId"])

        return await self._call(run)

    async def mute(self, node_id: int | str, mute: bool) -> None:
        async def run():
            response = await self.transport.request(
                "POST",
                "chat/mute",
                data={"node_id": node_id, "mute": "1" if mute else "0"},
            )
            body = response_json(response)
            if isinstance(body, dict) and body.get("error"):
                raise RequestFailedError(
                    str(body.get("msg") or body.get("error")),
                    status_code=getattr(response, "status_code", None),
                    body=response_text(response),
                )

        await self._call(run)
