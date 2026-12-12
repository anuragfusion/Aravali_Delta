def is_transient_status(status: int) -> bool:
    """A 5xx, a 408 (timeout) or a 429 (rate limit) may work on the next try; any other 4xx will not."""
    return status >= 500 or status in (408, 429)


class GatewayError(RuntimeError):
    """The LiteLLM proxy returned an error or was unreachable.

    `status` is the HTTP status when there was a response. `detail` is the provider's own words
    (cut short): they can quote the request, so they are never in `str()` and never logged at INFO."""

    def __init__(self, message: str, status: int | None = None, detail: str | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.detail = detail


class OffSchemaError(GatewayError):
    """A model response did not validate against its schema. Rejected, never coerced."""


class OutputTruncatedError(OffSchemaError):
    """The model stopped at the token limit (finish_reason=length). Its reply is never trusted, even
    when the JSON happens to parse: rows may be missing. A cause to fix with a limit, not a model fault."""


class EmbeddingDimensionError(GatewayError):
    """The embedding model returned a vector of the wrong size: a config or model mismatch."""


class ByoError(Exception):
    """Base for tenant-model failures. Messages name fields and causes, never secret values."""


class InvalidCredentialsError(ByoError, ValueError):
    """What the tenant supplied is malformed or does not match the catalog entry."""


class UnknownCatalogEntryError(ByoError):
    """The catalog id, or the task for it, is not offered."""


class ModelLimitError(ByoError):
    """The tenant already holds the maximum number of saved models."""


class ModelNotFoundError(ByoError):
    """No such saved model for this tenant. Also what another tenant's id looks like."""


class ProviderRejectedError(ByoError):
    """The test call failed: the provider refused the key, the model, or the region."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason
