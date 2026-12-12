"""Data models for Paperless-ngx API responses.

Field policy: a field without a default is one that API version 10 always
sends. ``X | None`` marks a field the server can send as null. Fields that
newer servers add are ignored, so they do not break parsing.

Models are frozen, except documents: they track changes and save them, see
TrackedEntity.
"""

from collections.abc import Mapping
import copy
from dataclasses import Field, dataclass, fields
from datetime import date, datetime
from enum import StrEnum
import json
from typing import TYPE_CHECKING, Any, ClassVar, Final, Protocol, Self, cast, override

from mashumaro import DataClassDictMixin
from mashumaro.config import BaseConfig
from mashumaro.exceptions import InvalidFieldValue, MissingField

from .exceptions import PaperlessResponseError

if TYPE_CHECKING:
    from ._transport import Transport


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


type JsonValue = (
    str | int | float | bool | list[JsonValue] | dict[str, JsonValue] | None
)


class PaperlessEntity(PaperlessModel):
    """Base class of the objects of a collection, such as documents or tags.

    Every object of a collection has a unique ID. Subclasses declare the id
    field themselves, so that frozen and changeable dataclasses share this
    base, and changeable ones can make it final.
    """

    if TYPE_CHECKING:

        @property
        def id(self) -> int:
            """Return the ID of the object."""


class HasId(Protocol):
    """An object with an ID, such as a tag or a correspondent."""

    @property
    def id(self) -> int:
        """Return the ID of the object."""


def id_of(item: int | HasId) -> int:
    """Return an ID, or the ID of an object such as a tag."""
    item_id = item if isinstance(item, int) else getattr(item, "id", None)
    if isinstance(item_id, bool) or not isinstance(item_id, int):
        msg = f"Expected an ID or an object with an ID, got {item!r}"
        raise TypeError(msg)
    return item_id


def custom_field_json(value: JsonValue | date) -> JsonValue:
    """Return the value of a custom field as it is sent to the server.

    A date becomes an ISO date text. Raises TypeError for a value that is
    not JSON, and for a datetime, since custom fields hold dates.
    """
    if isinstance(value, datetime):
        msg = f"Expected a JSON value or a date, got {value!r}"
        raise TypeError(msg)
    if isinstance(value, date):
        return value.isoformat()
    try:
        json.dumps(value, allow_nan=False)
    except (TypeError, ValueError) as err:
        msg = f"Expected a JSON value or a date, got {value!r}"
        raise TypeError(msg) from err
    return value


def field_names(model: type[PaperlessModel]) -> str:
    """Return the fields of a model as the "fields" parameter lists them."""
    return ",".join(item.name for item in fields(cast(Any, model)))


@dataclass(frozen=True, slots=True)
class FieldChange:
    """A changed field: its value when the object was loaded and now."""

    old: Any
    new: Any


class TrackedEntity(PaperlessEntity):
    """Base class of objects that track their changes and save them.

    The object remembers the values of its fields when it is loaded, and
    save() sends only the fields that differ from them, so changes inside
    lists, such as ``document.tags.append(3)``, count too. Assigning to a
    field the server does not let clients change raises AttributeError.

    Objects loaded through a PaperlessClient can be saved, refreshed and
    deleted. Other objects, such as ones created with ``dataclasses.replace``,
    raise RuntimeError for that.
    """

    # The path of the objects below the API, such as "documents/".
    _path: ClassVar[str]
    # Fields the server does not let clients change.
    _read_only: ClassVar[frozenset[str]] = frozenset({"id"})
    # Read-only fields that responses to changes leave out; they keep their
    # value.
    _kept_on_save: ClassVar[frozenset[str]] = frozenset()
    # Whether the endpoint takes the "fields" parameter.
    _limits_fields: ClassVar[bool] = False

    def __post_init__(self) -> None:
        """Remember the values of the fields."""
        # Lists given to the constructor, for example by dataclasses.replace(),
        # are copied, so that changing them does not change other objects.
        for item in self._fields():
            if isinstance(value := getattr(self, item.name), list):
                object.__setattr__(self, item.name, copy.deepcopy(value))
        # Declared here instead of in the class, where the parser would take
        # them for fields.
        self._transport: Transport | None = None
        self._snapshot: dict[str, Any] = self._copy_values()

    @override
    def __setattr__(self, name: str, value: Any) -> None:
        """Reject changes to fields the server does not let clients change."""
        # The fields are set before the snapshot while the object is built.
        if name in self._read_only and "_snapshot" in self.__dict__:
            msg = f"{type(self).__name__}.{name} cannot be changed"
            raise AttributeError(msg)
        super().__setattr__(name, value)

    @property
    def changes(self) -> dict[str, FieldChange]:
        """Return the fields that changed since the object was loaded."""
        return {
            name: FieldChange(copy.deepcopy(old), getattr(self, name))
            for name, old in self._snapshot.items()
            if getattr(self, name) != old
        }

    @property
    def is_changed(self) -> bool:
        """Return whether a field changed since the object was loaded."""
        return any(getattr(self, name) != old for name, old in self._snapshot.items())

    def discard_changes(self) -> None:
        """Set the fields back to their values when the object was loaded."""
        for name, old in self._snapshot.items():
            setattr(self, name, copy.deepcopy(old))

    async def save(self) -> None:
        """Send the changed fields to the server and take over its response.

        Sends nothing if no field changed. Afterwards the object holds the
        values the server returned, and they count as unchanged.
        """
        await self._save({})

    async def refresh(self) -> None:
        """Load the object again from the server, discarding local changes."""
        transport = self._bound()
        data = await transport.get_json(self._url(), query=self._fields_query([]))
        self._take_over(parse_model(type(self), data), keep=frozenset(), sent=None)

    async def delete(self) -> None:
        """Delete the object on the server."""
        await self._bound().request("DELETE", self._url())

    async def _save(self, extra: Mapping[str, Any]) -> None:
        """Send the changed fields and write-only values such as flags."""
        changed = self.changes
        if not changed and not extra:
            return
        transport = self._bound()
        values = self.to_dict()
        body = {name: values[name] for name in changed} | dict(extra)
        sent = self._copy_values()
        response = await transport.request(
            "PATCH",
            self._url(),
            query=self._fields_query(list(extra)),
            json_body=body,
        )
        self._take_over(
            parse_model(type(self), response.json()),
            keep=self._kept_on_save,
            sent=sent,
        )

    def _take_over(
        self, loaded: Self, *, keep: frozenset[str], sent: dict[str, Any] | None
    ) -> None:
        """Take over the values of an object the server returned.

        sent holds the values when the request was sent. A field changed
        while waiting for the server keeps its value and stays changed.
        """
        for item in self._fields():
            name = item.name
            value = getattr(loaded, name)
            if value is None and name in keep:
                continue
            if sent is not None and name in sent and getattr(self, name) != sent[name]:
                continue
            # Also read-only fields, which the server may have changed.
            object.__setattr__(self, name, value)
        self._snapshot = loaded._copy_values()

    def _copy_values(self) -> dict[str, Any]:
        """Return copies of the values of the fields that can be changed."""
        return {
            item.name: _copy(getattr(self, item.name))
            for item in self._fields()
            if item.name not in self._read_only
        }

    def _fields(self) -> tuple[Field[Any], ...]:
        """Return the fields of the dataclass."""
        return fields(cast(Any, self))

    def _fields_query(self, written: list[str]) -> dict[str, str] | None:
        """Return the "fields" parameter, with fields only written.

        The server ignores written fields that are missing from it, so
        write-only fields such as flags are added.
        """
        if not self._limits_fields:
            return None
        return {"fields": ",".join([field_names(type(self)), *written])}

    def _url(self) -> str:
        """Return the path of the object below the API."""
        return f"{self._path}{self.id}/"

    def _bound(self) -> Transport:
        """Return the transport the object was loaded with."""
        if self._transport is None:
            msg = (
                f"The {type(self).__name__} was not loaded through a "
                "PaperlessClient, so it cannot be saved, refreshed or deleted"
            )
            raise RuntimeError(msg)
        return self._transport


def _copy(value: Any) -> Any:
    """Return a copy of a mutable value, such as a list, or the value itself."""
    return (
        value
        if isinstance(value, str | int | float | date | None)
        else copy.deepcopy(value)
    )


def parse_model[ModelT: PaperlessModel](
    model: type[ModelT], data: Any, *, transport: Transport | None = None
) -> ModelT:
    """Build a model from a JSON object, or raise a response error.

    A TrackedEntity is bound to the transport, so it can be saved.
    """
    if not isinstance(data, dict):
        msg = f"Expected a JSON object for {model.__name__}, got {type(data).__name__}"
        raise PaperlessResponseError(msg)
    try:
        instance = model.from_dict(data)
    except (MissingField, InvalidFieldValue) as err:
        msg = f"Unexpected response for {model.__name__}: {err}"
        raise PaperlessResponseError(msg) from err
    if transport is not None and isinstance(instance, TrackedEntity):
        object.__setattr__(instance, "_transport", transport)
    return instance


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

    id: int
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


@dataclass(kw_only=True)
class Document(TrackedEntity):
    """Metadata of a document from /api/documents/, without its content.

    The client requests exactly these fields. created is a date since API
    version 9. user_can_change tells whether the user of the token may change
    the document; responses to changes leave it out, so save() keeps it.
    custom_fields lists the custom fields on the document with their values.

    A document tracks its changes: change its fields and call save(), see
    TrackedEntity. id, added, original_file_name and user_can_change cannot
    be changed. A document is not hashable, since it can change.
    """

    _path: ClassVar[str] = "documents/"
    _read_only: ClassVar[frozenset[str]] = frozenset(
        {"id", "added", "original_file_name", "user_can_change"}
    )
    _kept_on_save: ClassVar[frozenset[str]] = frozenset({"user_can_change"})
    _limits_fields: ClassVar[bool] = True

    id: Final[int]
    title: str
    tags: list[int]
    correspondent: int | None
    document_type: int | None
    created: date
    added: Final[datetime]
    archive_serial_number: int | None
    original_file_name: Final[str | None]
    custom_fields: list[CustomFieldInstance]
    user_can_change: Final[bool | None] = None

    @override
    async def save(self, *, remove_inbox_tags: bool = False) -> None:
        """Send the changed fields to the server and take over its response.

        remove_inbox_tags also removes every inbox tag and its child tags on
        the server, except inbox tags that the changed tags add. Without it,
        nothing is sent if no field changed. Needs the permission to change
        the document. The server checks all values, so for example a
        document link to a document the user may not change is rejected.
        """
        await self._save({"remove_inbox_tags": True} if remove_inbox_tags else {})

    def custom_field_value(self, field: int | CustomField, default: Any = None) -> Any:
        """Return the value of a custom field, or default if it is not on it.

        The value is the JSON value, for example an ISO date text for a date
        field. A field on the document without a value returns None.
        """
        field_id = id_of(field)
        for instance in self.custom_fields:
            if instance.field == field_id:
                return instance.value
        return default

    def set_custom_field(
        self, field: int | CustomField, value: JsonValue | date
    ) -> None:
        """Set the value of a custom field, and add the field if it is missing.

        The value is sent as JSON; a date becomes an ISO date text. Raises
        TypeError for a value that is not JSON.
        """
        field_id = id_of(field)
        instance = CustomFieldInstance(field=field_id, value=custom_field_json(value))
        for index, current in enumerate(self.custom_fields):
            if current.field == field_id:
                self.custom_fields[index] = instance
                return
        self.custom_fields.append(instance)

    def remove_custom_field(self, field: int | CustomField) -> None:
        """Remove a custom field from the document, if it is on it."""
        field_id = id_of(field)
        self.custom_fields = [
            instance for instance in self.custom_fields if instance.field != field_id
        ]


@dataclass(frozen=True, kw_only=True)
class Tag(PaperlessEntity):
    """A tag from /api/tags/.

    Documents with an inbox tag are in the inbox. More than one tag can be
    an inbox tag.
    """

    id: int
    name: str
    is_inbox_tag: bool


@dataclass(frozen=True, kw_only=True)
class Correspondent(PaperlessEntity):
    """A correspondent from /api/correspondents/."""

    id: int
    name: str


@dataclass(frozen=True, kw_only=True)
class DocumentType(PaperlessEntity):
    """A document type from /api/document_types/."""

    id: int
    name: str
