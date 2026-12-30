"""Safe V2 error classes; no credentials or arbitrary response bodies in messages."""

from ..core.exceptions import RequestFailedError


class V2RequestError(RequestFailedError):
    def __init__(
        self, message: str, *, status_code: int | None = None, codes: tuple[str, ...] = ()
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.codes = codes


class V2NotFoundError(V2RequestError):
    pass


class V2ResponseError(V2RequestError):
    """The operation returned a response that does not confirm the requested result."""


class V2UncertainWriteError(V2RequestError):
    """A mutation may have been accepted; reconcile before explicitly retrying."""
