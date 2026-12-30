"""Configuration for the independent API-key-authenticated V2 client."""

from dataclasses import dataclass, field


@dataclass
class GGselV2Config:
    api_key: str | None = field(default=None, repr=False)
    base_url: str = "https://seller.ggsel.com/"
    request_timeout: float = 10.0
    locale: str = "ru"
    user_agent: str | None = None
    proxy: str | None = field(default=None, repr=False)
