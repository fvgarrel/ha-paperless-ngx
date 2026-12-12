"""Data models for Paperless-ngx API responses."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Self, override

from mashumaro import DataClassDictMixin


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
class DocumentFileTypeCount(DataClassDictMixin):
    """Number of documents of one MIME type."""

    mime_type: str
    mime_type_count: int


@dataclass(frozen=True, kw_only=True)
class Statistics(DataClassDictMixin):
    """Response of /api/statistics/.

    Counts only include what the user of the token may see.
    """

    documents_total: int = 0
    documents_inbox: int | None = None
    inbox_tag: int | None = None
    inbox_tags: list[int] | None = None
    document_file_type_counts: list[DocumentFileTypeCount] = field(default_factory=list)
    # Paperless-ngx 2.x reports null when the user can see no documents.
    character_count: int | None = None
    tag_count: int = 0
    correspondent_count: int = 0
    document_type_count: int = 0
    storage_path_count: int = 0
    current_asn: int | None = None


@dataclass(frozen=True, kw_only=True)
class StorageStatus(DataClassDictMixin):
    """Size of the media storage in bytes."""

    total: int | None = None
    available: int | None = None


@dataclass(frozen=True, kw_only=True)
class MigrationStatus(DataClassDictMixin):
    """State of the database migrations."""

    latest_migration: str | None = None
    unapplied_migrations: list[str] = field(default_factory=list)


@dataclass(frozen=True, kw_only=True)
class DatabaseStatus(DataClassDictMixin):
    """State of the database."""

    type: str | None = None
    url: str | None = None
    status: ServiceStatus = ServiceStatus.UNKNOWN
    error: str | None = None
    migration_status: MigrationStatus | None = None


@dataclass(frozen=True, kw_only=True)
class TasksStatus(DataClassDictMixin):
    """State of the background services."""

    redis_url: str | None = None
    redis_status: ServiceStatus = ServiceStatus.UNKNOWN
    redis_error: str | None = None
    celery_url: str | None = None
    celery_status: ServiceStatus = ServiceStatus.UNKNOWN
    celery_error: str | None = None
    index_status: ServiceStatus = ServiceStatus.UNKNOWN
    index_last_modified: datetime | None = None
    index_error: str | None = None
    classifier_status: ServiceStatus = ServiceStatus.UNKNOWN
    classifier_last_trained: datetime | None = None
    classifier_error: str | None = None
    sanity_check_status: ServiceStatus = ServiceStatus.UNKNOWN
    sanity_check_last_run: datetime | None = None
    sanity_check_error: str | None = None


@dataclass(frozen=True, kw_only=True)
class Status(DataClassDictMixin):
    """Response of /api/status/. Needs the system status permission."""

    pngx_version: str | None = None
    server_os: str | None = None
    install_type: str | None = None
    storage: StorageStatus | None = None
    database: DatabaseStatus | None = None
    tasks: TasksStatus | None = None


@dataclass(frozen=True, kw_only=True)
class RemoteVersion(DataClassDictMixin):
    """Response of /api/remote_version/.

    The server reports "0.0.0" when it could not check for a new release.
    """

    version: str | None = None
    update_available: bool = False
