"""Official GGsel Seller API V2, separate from the existing V1 namespaces."""

from .client import GGselV2
from .config import GGselV2Config
from .exceptions import (
    V2NotFoundError,
    V2RequestError,
    V2ResponseError,
    V2UncertainWriteError,
)
from .types import Page, PageInfo

__all__ = [
    "GGselV2",
    "GGselV2Config",
    "Page",
    "PageInfo",
    "V2NotFoundError",
    "V2RequestError",
    "V2ResponseError",
    "V2UncertainWriteError",
]
