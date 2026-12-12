"""Asynchronous client for the Paperless-ngx REST API."""

from .client import PaperlessClient
from .const import API_VERSION, MIN_API_VERSION
from .exceptions import (
    PaperlessAuthenticationError,
    PaperlessConnectionError,
    PaperlessError,
    PaperlessForbiddenError,
    PaperlessInactiveUserError,
    PaperlessInvalidTokenError,
    PaperlessNotFoundError,
    PaperlessResponseError,
    PaperlessTimeoutError,
    PaperlessUnsupportedVersionError,
)
from .models import (
    DatabaseStatus,
    DocumentFileTypeCount,
    MigrationStatus,
    RemoteVersion,
    ServiceStatus,
    Statistics,
    Status,
    StorageStatus,
    TasksStatus,
)

__all__ = [
    "API_VERSION",
    "MIN_API_VERSION",
    "DatabaseStatus",
    "DocumentFileTypeCount",
    "MigrationStatus",
    "PaperlessAuthenticationError",
    "PaperlessClient",
    "PaperlessConnectionError",
    "PaperlessError",
    "PaperlessForbiddenError",
    "PaperlessInactiveUserError",
    "PaperlessInvalidTokenError",
    "PaperlessNotFoundError",
    "PaperlessResponseError",
    "PaperlessTimeoutError",
    "PaperlessUnsupportedVersionError",
    "RemoteVersion",
    "ServiceStatus",
    "Statistics",
    "Status",
    "StorageStatus",
    "TasksStatus",
]
