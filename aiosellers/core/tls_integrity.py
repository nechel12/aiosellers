"""Opt-in integrity check for a pre-provisioned native TLS library."""

from __future__ import annotations

import hashlib
import hmac
import os
import re
from pathlib import Path

from .exceptions import ConfigurationError


def validate_tls_library() -> None:
    """Verify the exact local native binary before constructing a transport.

    Set both variables before importing tls_requests. The digest must come
    from a trusted source; the local binary and its parent directories must be
    protected from untrusted writes. The underlying downloader is unchanged
    when the opt-in is absent.
    """
    expected = os.getenv("AIOSELLERS_TLS_SHA256")
    if expected is None:
        return
    if not re.fullmatch(r"[a-fA-F0-9]{64}", expected):
        raise ConfigurationError("AIOSELLERS_TLS_SHA256 must contain a SHA-256 hex digest.")
    configured = os.getenv("TLS_LIBRARY_PATH")
    if not configured or not Path(configured).is_absolute():
        raise ConfigurationError("TLS_LIBRARY_PATH must be an absolute path in verified mode.")
    try:
        path = Path(configured).resolve(strict=True)
        if not path.is_file():
            raise ConfigurationError("TLS_LIBRARY_PATH must name a regular file.")
        with path.open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
    except OSError:
        raise ConfigurationError("Unable to read the configured TLS library.") from None
    if not hmac.compare_digest(actual, expected.lower()):
        raise ConfigurationError("Configured TLS library failed SHA-256 verification.")

    # The wrapper captures its path on import and caches its loaded handle.
    # Fail closed if previously initialized against another path.
    from tls_requests.models import libraries

    selected = getattr(libraries, "TLS_LIBRARY_PATH", None)
    if not selected or Path(selected).resolve() != path:
        raise ConfigurationError("Configure TLS_LIBRARY_PATH before importing tls_requests.")
    loaded = getattr(libraries.TLSLibrary, "_PATH", None)
    if loaded and Path(loaded).resolve() != path:
        raise ConfigurationError("A different TLS library is already loaded in this process.")
