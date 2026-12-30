"""Official V2 background job lookup and mutation receipts."""

import re

from pydantic import ConfigDict, Field, field_validator

from .exceptions import V2ResponseError
from .transport import V2Transport
from .types import JsonObject, V2Model


def _job_id(value: str) -> str:
    # Match the transport's relative endpoint grammar. It permits UUID-like
    # and other ASCII alphanumeric IDs, but not separators or dot segments.
    if not isinstance(value, str) or re.fullmatch(r"[A-Za-z0-9_-]+", value) is None:
        raise ValueError("job_id must be a non-empty path identifier")
    return value


class JobEnqueued(V2Model):
    """The server acknowledged an asynchronous job, not its completion."""

    model_config = ConfigDict(strict=True, hide_input_in_errors=True)

    success: bool
    job_id: str

    @field_validator("success", mode="before")
    @classmethod
    def validate_success(cls, value):
        if value is not True:
            raise ValueError("asynchronous job was not confirmed")
        return value

    @field_validator("job_id")
    @classmethod
    def validate_id(cls, value: str) -> str:
        return _job_id(value)


class JobResult(V2Model):
    job_id: str
    status: str
    results: JsonObject = Field(repr=False)


class _JobResponse(V2Model):
    data: JobResult


class JobsAPI:
    def __init__(self, transport: V2Transport) -> None:
        self._transport = transport

    async def get(self, job_id: str) -> JobResult:
        """Return pending, completed, failed (or a future status) for this job."""
        path = f"async_job_results/{_job_id(job_id)}"
        response = await self._transport.request("GET", path)
        result = _JobResponse.model_validate(response).data
        if result.job_id != job_id:
            raise V2ResponseError("GGsel V2 returned a different job identifier", status_code=200)
        return result
