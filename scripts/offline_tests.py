"""Run unit tests without outbound Python sockets or DNS.

The native transport must be mocked in unit tests. Do not configure real
seller credentials for these runs.
"""

from __future__ import annotations

import os
import sys

import pytest

CREDENTIALS = (
    "FUNPAY_GOLDEN_KEY",
    "PLAYEROK_ACCESS_TOKEN",
    "GGSEL_API_KEY",
    "GGSEL_V2_API_KEY",
    "GGSEL_SELLER_ID",
)


def deny_network(event: str, args: tuple[object, ...]) -> None:
    if event in {"socket.connect", "socket.getaddrinfo", "socket.gethostbyname"}:
        raise RuntimeError("Unit tests must mock external network operations")


def main() -> int:
    for name in CREDENTIALS:
        os.environ.pop(name, None)
    sys.addaudithook(deny_network)
    return pytest.main(sys.argv[1:])


if __name__ == "__main__":
    raise SystemExit(main())
