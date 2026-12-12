"""Data models for Paperless-ngx API responses.

Field policy: a field without a default is one that API version 10 always
sends. ``X | None`` marks a field the server can send as null. Fields that
newer servers add are ignored, so they do not break parsing.
"""

from dataclasses import dataclass
from datetime import date, datetime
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


@dataclass(frozen=True, kw_only=True)
class PaperlessEntity(PaperlessModel):
    """Base class of the objects of a collection, such as documents or tags.

    Every object of a collection has a unique ID.
    """

    id: int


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


class CustomFieldDataType(StrEnum):
    """Data type of a custom field."""

    STRING = "string"
    URL = "url"
    DATE = "date"
    BOOLEAN = "boolean"
    INTEGER = "integer"
    FLOAT = "float"
    MONETARY = "monetary"
    DOCUMENT_LINK = "documentlink"
    SELECT = "select"
    LONG_TEXT = "longtext"
    UNKNOWN = "unknown"

    @classmethod
    @override
    def _missing_(cls, value: object) -> Self:
        """Map data types unknown to this client to UNKNOWN instead of failing."""
        return cls.UNKNOWN


@dataclass(frozen=True, kw_only=True)
class CustomField(PaperlessEntity):
    """A custom field from /api/custom_fields/.

    Listing the fields needs the permission to view custom fields.
    """

    name: str
    data_type: CustomFieldDataType


@dataclass(frozen=True, kw_only=True)
class CustomFieldInstance(PaperlessModel):
    """The value of a custom field on a document.

    The value is the JSON value the server sends, and its type depends on
    the data type of the field: a date field holds an ISO date such as
    "2026-12-31", a monetary field a text such as "EUR12.50". A field can be
    on a document without a value, which is None then.
    """

    field: int
    value: Any


@dataclass(frozen=True, kw_only=True)
class Document(PaperlessEntity):
    """Metadata of a document from /api/documents/, without its content.

    The client requests exactly these fields. created is a date since API
    version 9. user_can_change tells whether the user of the token may change
    the document; it is None in responses to changes, where the server sends
    the full permissions instead. custom_fields lists the custom fields on the
    document with their values.
    """

    title: str
    tags: list[int]
    correspondent: int | None
    document_type: int | None
    created: date
    added: datetime
    archive_serial_number: int | None
    original_file_name: str | None
    custom_fields: list[CustomFieldInstance]
    user_can_change: bool | None = None


@dataclass(frozen=True, kw_only=True)
class Tag(PaperlessEntity):
    """A tag from /api/tags/.

    Documents with an inbox tag are in the inbox. More than one tag can be
    an inbox tag.
    """

    name: str
    is_inbox_tag: bool


@dataclass(frozen=True, kw_only=True)
class Correspondent(PaperlessEntity):
    """A correspondent from /api/correspondents/."""

    name: str


@dataclass(frozen=True, kw_only=True)
class DocumentType(PaperlessEntity):
    """A document type from /api/document_types/."""

    name: str
