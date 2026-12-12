"""Exceptions raised by the Paperless-ngx client."""


class PaperlessError(Exception):
    """Base class for all errors raised by the client."""

    def __init__(
        self,
        message: str = "",
        *,
        status: int | None = None,
        detail: str | None = None,
    ) -> None:
        """Initialize the error with the HTTP status and server detail."""
        super().__init__(message)
        self.status = status
        self.detail = detail


class PaperlessConnectionError(PaperlessError):
    """The server could not be reached."""


class PaperlessTimeoutError(PaperlessConnectionError):
    """The server did not answer in time."""


class PaperlessAuthenticationError(PaperlessError):
    """The server rejected the credentials."""


class PaperlessInvalidTokenError(PaperlessAuthenticationError):
    """The API token is invalid."""


class PaperlessInactiveUserError(PaperlessAuthenticationError):
    """The user of the API token is inactive or deleted."""


class PaperlessForbiddenError(PaperlessError):
    """The user lacks the permission for the request."""


class PaperlessNotFoundError(PaperlessError):
    """The requested resource does not exist."""


class PaperlessUnsupportedVersionError(PaperlessError):
    """The server does not support the API version of the client."""


class PaperlessResponseError(PaperlessError):
    """The server answered with an error or an unexpected response."""
