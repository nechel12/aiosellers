from ...core.exceptions import AiosellersError, AuthError, TransientError
from ...core.exceptions import RateLimitedError as CommonRateLimitedError


class CloudflareDetected(AiosellersError):
    pass


class RequestFailedError(AiosellersError):
    pass


class RateLimitedError(CommonRateLimitedError, RequestFailedError):
    pass


class TransientRequestError(TransientError, RequestFailedError):
    pass


class Unauthorized(AuthError):
    pass


class DownloadTooLargeError(RequestFailedError):
    """The attachment exceeded the configured byte limit."""


class GraphQLError(AiosellersError):
    pass


class PersistedQueryExpired(GraphQLError):
    """Playerok rejected a stored query hash, so the frontend contract has changed."""


class UnsupportedPaymentProvider(Exception):
    pass


class MessageNotDeliveredError(Exception):
    pass


class PaginationError(AiosellersError):
    """The upstream page claims more results but does not advance its cursor."""


class DealStatusNotConfirmedError(AiosellersError):
    """The requested mutation did not return or confirm its target status."""


class PartialMessageDeliveryError(MessageNotDeliveredError):
    """Photo delivery is confirmed but the following text is not confirmed."""

    def __init__(self, photo_message_id: str) -> None:
        self.photo_message_id = photo_message_id
        super().__init__(
            f"Photo message {photo_message_id} was delivered, but text delivery is unconfirmed; "
            "do not retry the whole combined message."
        )
