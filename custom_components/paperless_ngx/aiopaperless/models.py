"""Data models for Paperless-ngx API responses.

Field policy: a field without a default is one that API version 10 always
sends. ``X | None`` marks a field the server can send as null. Fields that
newer servers add are ignored, so they do not break parsing.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any, Self, override

from mashumaro import DataClassDictMixin
from mashumaro.config import BaseConfig


def _strict_str(value: object) -> str:
    """Return a string value and reject everything else."""
    if not isinstance(value, str):
        msg = f"Expected a string, got {type(value).__name__}"
        raise TypeError(msg)
    return value


class PaperlessModel(DataClassDictMixin):
    """Base class of all response models."""

    class Config(BaseConfig):
        """Parsing options shared by all models."""

        # Ignore fields this client does not know yet.
        forbid_extra_keys = False
        # Reject other values in text fields instead of converting them, so
        # that, for example, a null does not become the text "None".
        serialization_strategy = {str: {"deserialize": _strict_str}}


class ServiceStatus(StrEnum):
    """Health of a service reported by the system status endpoint."""

    OK = "OK"
    ERROR = "ERROR"
    WARNING = "WARNING"
    UNKNOWN = "UNKNOWN"

    @classmethod
    @override
    def _missing_(cls, value: object) -> Self:
        """Map values unknown to this client to UNKNOWN instead of failing."""
        return cls.UNKNOWN


@dataclass(frozen=True, kw_only=True)
class DocumentFileTypeCount(PaperlessModel):
    """Number of documents of one MIME type."""

    mime_type: str
    mime_type_count: int


@dataclass(frozen=True, kw_only=True)
class Statistics(PaperlessModel):
    """Response of /api/statistics/.

    Counts only include what the user of the token may see. The inbox
    fields are None if no inbox tag exists.
    """

    documents_total: int
    documents_inbox: int | None
    inbox_tag: int | None
    inbox_tags: list[int] | None
    document_file_type_counts: list[DocumentFileTypeCount]
    character_count: int
    tag_count: int
    correspondent_count: int
    document_type_count: int
    storage_path_count: int
    current_asn: int


@dataclass(frozen=True, kw_only=True)
class StorageStatus(PaperlessModel):
    """Size of the media storage in bytes."""

    total: int
    available: int


@dataclass(frozen=True, kw_only=True)
class MigrationStatus(PaperlessModel):
    """State of the database migrations."""

    latest_migration: str | None
    unapplied_migrations: list[str]


@dataclass(frozen=True, kw_only=True)
class DatabaseStatus(PaperlessModel):
    """State of the database."""

    type: str
    url: str
    status: ServiceStatus
    error: str | None
    migration_status: MigrationStatus


@dataclass(frozen=True, kw_only=True)
class SystemTasksStatus(PaperlessModel):
    """State of the background services."""

    redis_url: str
    redis_status: ServiceStatus
    redis_error: str | None
    celery_url: str | None
    celery_status: ServiceStatus
    celery_error: str | None
    index_status: ServiceStatus
    index_last_modified: datetime | None
    index_error: str | None
    classifier_status: ServiceStatus
    classifier_last_trained: datetime | None
    classifier_error: str | None
    sanity_check_status: ServiceStatus
    sanity_check_last_run: datetime | None
    sanity_check_error: str | None


@dataclass(frozen=True, kw_only=True)
class SystemStatus(PaperlessModel):
    """Response of /api/status/. Needs the system status permission."""

    pngx_version: str
    server_os: str
    install_type: str
    storage: StorageStatus
    database: DatabaseStatus
    tasks: SystemTasksStatus


@dataclass(frozen=True, kw_only=True)
class RemoteVersion(PaperlessModel):
    """Response of /api/remote_version/.

    The server reports "0.0.0" when it could not check for a new release.
    """

    version: str
    update_available: bool


@dataclass(frozen=True, kw_only=True)
class Profile(PaperlessModel):
    """Response of /api/profile/ for the user of the token.

    Every authenticated user may read it. The response also contains the
    API token and has no username; neither is part of this model.
    """

    email: str
    first_name: str
    last_name: str


@dataclass(frozen=True, kw_only=True)
class UiSettingsUser(PaperlessModel):
    """The user of the token as reported by /api/ui_settings/.

    The server leaves out first and last name if they are empty.
    """

    id: int
    username: str
    is_staff: bool
    is_superuser: bool
    groups: list[int]
    first_name: str = ""
    last_name: str = ""


@dataclass(frozen=True, kw_only=True)
class UiSettings(PaperlessModel):
    """Response of /api/ui_settings/.

    settings holds the settings of the web interface as sent by the server.
    permissions lists the permissions of the user, such as "view_document".
    """

    user: UiSettingsUser
    settings: dict[str, Any]
    permissions: list[str]
