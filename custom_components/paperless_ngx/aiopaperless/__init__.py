"""Asynchronous client for the Paperless-ngx REST API."""

from .client import PaperlessClient
from .const import API_VERSION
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
    PaperlessValidationError,
)
from .models import (
    DatabaseStatus,
    DocumentFileTypeCount,
    MigrationStatus,
    PaperlessModel,
    RemoteVersion,
    ServiceStatus,
    Statistics,
    StorageStatus,
    SystemStatus,
    SystemTasksStatus,
)
from .resources import DocumentsResource

__all__ = [
    "API_VERSION",
    "DatabaseStatus",
    "DocumentFileTypeCount",
    "DocumentsResource",
    "MigrationStatus",
    "PaperlessAuthenticationError",
    "PaperlessClient",
    "PaperlessConnectionError",
    "PaperlessError",
    "PaperlessForbiddenError",
    "PaperlessInactiveUserError",
    "PaperlessInvalidTokenError",
    "PaperlessModel",
    "PaperlessNotFoundError",
    "PaperlessResponseError",
    "PaperlessTimeoutError",
    "PaperlessUnsupportedVersionError",
    "PaperlessValidationError",
    "RemoteVersion",
    "ServiceStatus",
    "Statistics",
    "StorageStatus",
    "SystemStatus",
    "SystemTasksStatus",
]
