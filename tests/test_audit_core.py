from __future__ import annotations

import asyncio
import hashlib
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from aiosellers import SQLiteStateStore
from aiosellers.core.exceptions import ConfigurationError
from aiosellers.core.identity_map import IdentityMap
from aiosellers.core.tls_integrity import validate_tls_library


class SQLiteAuditTests(unittest.IsolatedAsyncioTestCase):
    async def test_cancelled_write_holds_lock_until_thread_finishes(self):
        started = threading.Event()
        release = threading.Event()
        written = threading.Event()

        class SlowStore(SQLiteStateStore):
            def _write(self, key: str, payload: str) -> None:
                started.set()
                if not release.wait(5):
                    raise TimeoutError("test barrier not released")
                super()._write(key, payload)
                written.set()

        store = SlowStore(":memory:")
        task = asyncio.create_task(store.set("key", "value"))
        closing = None
        try:
            self.assertTrue(await asyncio.to_thread(started.wait, 2))
            task.cancel()
            await asyncio.sleep(0)
            task.cancel()
            closing = asyncio.create_task(store.close())
            await asyncio.sleep(0)
            self.assertFalse(task.done())
            self.assertFalse(closing.done())
        finally:
            release.set()
            result = await asyncio.gather(task, return_exceptions=True)
            if closing is not None:
                await closing
            else:
                await store.close()
        self.assertIsInstance(result[0], asyncio.CancelledError)
        self.assertTrue(written.is_set())


class IdentityAuditTests(unittest.TestCase):
    def test_discard_invalidates_only_requested_key(self):
        cache: IdentityMap[str, object] = IdentityMap()
        item = cache.set("a", object())
        other = cache.set("b", object())
        cache.discard("a")
        cache.discard("missing")
        self.assertIsNone(cache.get("a"))
        self.assertIs(cache.get("b"), other)
        self.assertIsNot(cache.get_or_create("a", object), item)


class TLSIntegrityTests(unittest.TestCase):
    def test_bad_digest_and_missing_path_fail_before_transport(self):
        for env in (
            {"AIOSELLERS_TLS_SHA256": "bad"},
            {"AIOSELLERS_TLS_SHA256": "a" * 64},
            {"AIOSELLERS_TLS_SHA256": "a" * 64, "TLS_LIBRARY_PATH": "/missing"},
        ):
            with self.subTest(env=env), patch.dict("os.environ", env, clear=True):
                with self.assertRaises(ConfigurationError):
                    validate_tls_library()

    def test_verified_path_and_mismatch(self):
        from tls_requests.models import libraries

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "placeholder.so"
            path.write_bytes(b"synthetic test data only")
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            with (
                patch.dict(
                    "os.environ",
                    {"AIOSELLERS_TLS_SHA256": digest, "TLS_LIBRARY_PATH": str(path)},
                    clear=True,
                ),
                patch.object(libraries, "TLS_LIBRARY_PATH", str(path)),
                patch.object(libraries.TLSLibrary, "_PATH", None),
            ):
                validate_tls_library()
                with patch.object(libraries, "TLS_LIBRARY_PATH", None):
                    with self.assertRaises(ConfigurationError):
                        validate_tls_library()
                with patch.object(libraries.TLSLibrary, "_PATH", str(path.with_name("other.so"))):
                    with self.assertRaises(ConfigurationError):
                        validate_tls_library()
                path.write_bytes(b"changed")
                with self.assertRaises(ConfigurationError):
                    validate_tls_library()

    def test_default_preserves_compatibility(self):
        with patch.dict("os.environ", {}, clear=True):
            validate_tls_library()


class HubLoggingTests(unittest.IsolatedAsyncioTestCase):
    async def test_hub_log_policy_omits_raw_exception_text(self):
        from aiosellers import SellerHub

        class StubClient:
            async def close(self):
                raise RuntimeError("PRIVATE_FIXTURE close")

            async def start(self):
                pass

            async def listen(self, **options):
                raise RuntimeError("PRIVATE_FIXTURE stream")
                yield  # pragma: no cover

        hub = SellerHub()
        hub.add(StubClient(), platform="ggsel")
        with self.assertLogs("aiosellers.hub", level="WARNING") as logs:
            self.assertEqual([event async for event in hub.stream()], [])
            await hub.close()
        self.assertNotIn("PRIVATE_FIXTURE", "\n".join(logs.output))
        self.assertIn("RuntimeError", "\n".join(logs.output))
