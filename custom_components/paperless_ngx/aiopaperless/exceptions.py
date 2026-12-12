"""Exceptions raised by the Paperless-ngx client."""

from collections.abc import Mapping
from typing import Any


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


class PaperlessValidationError(PaperlessResponseError):
    """The server rejected the data of the request (HTTP 400).

    errors holds the error messages by field, as the server sent them,
    for example ``{"name": ["This field is required."]}``.
    """

    def __init__(
        self,
        message: str = "",
        *,
        status: int | None = None,
        detail: str | None = None,
        errors: Mapping[str, Any] | None = None,
    ) -> None:
        """Initialize the error with the errors by field."""
        super().__init__(message, status=status, detail=detail)
        self.errors: Mapping[str, Any] = errors or {}


class PaperlessTaskError(PaperlessError):
    """A task on the server, such as a bulk edit, failed or was revoked.

    task_id is the ID of the task, task_status its final status, for
    example ``failure``, and detail the error message of the server, if any.
    """

    def __init__(
        self,
        message: str = "",
        *,
        task_id: str,
        task_status: str,
        detail: str | None = None,
    ) -> None:
        """Initialize the error with the task ID and status."""
        super().__init__(message, detail=detail)
        self.task_id = task_id
        self.task_status = task_status
