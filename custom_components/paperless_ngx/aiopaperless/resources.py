"""Endpoint groups of the Paperless-ngx client, such as client.documents."""

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Callable, Collection, Iterable
import dataclasses
from typing import Any, ClassVar, Final, override

from ._transport import Transport, parse_model
from .exceptions import PaperlessResponseError
from .fields import Condition, DocumentFields, NamedObjectFields, TagFields
from .models import (
    Correspondent,
    CustomField,
    CustomFieldInstance,
    Document,
    DocumentType,
    PaperlessEntity,
    Tag,
)
from .query import DocumentQuery, Endpoint, OrderKey, Query

# The document endpoints can leave out fields. Requesting only the fields of
# the model keeps the large content field out of the response.
DOCUMENT_FIELD_NAMES: Final = tuple(
    field.name for field in dataclasses.fields(Document)
)
DOCUMENT_FIELDS: Final = ",".join(DOCUMENT_FIELD_NAMES)


class Resource:
    """Base class of an endpoint group that shares the client's transport.

    Endpoints that return a single object, such as statistics, are methods of
    the client. Endpoints that belong to a collection, such as documents or
    tags, are grouped in a resource.
    """

    def __init__(self, transport: Transport) -> None:
        """Initialize the resource with the transport of the client."""
        self._transport = transport


class QueryResource[ModelT: PaperlessEntity, FieldsT, QueryT: Query[Any, Any]](
    Resource, ABC
):
    """Base class of a collection that works like a query of all its objects.

    ``client.tags.where(...)`` starts a query, and ``await client.tags.to_list()``
    returns all tags.
    """

    _path: ClassVar[str]
    _model: type[ModelT]
    _fields: FieldsT
    # Value of the "fields" parameter that limits responses to the model,
    # for endpoints that support it.
    _response_fields: ClassVar[str | None] = None

    def query(self) -> QueryT:
        """Return a query of all objects of the collection."""
        return self._new_query(
            Endpoint(
                transport=self._transport,
                path=self._path,
                model=self._model,
                fields=self._fields,
                response_fields=self._response_fields,
            )
        )

    @abstractmethod
    def _new_query(self, endpoint: Endpoint[ModelT, FieldsT]) -> QueryT:
        """Return a query of all objects of an endpoint."""

    def where(self, predicate: Callable[[FieldsT], Condition]) -> QueryT:
        """Return a query of the objects that meet a condition, see Query.where()."""
        return self.query().where(predicate)

    def order_by(
        self, key: Callable[[FieldsT], OrderKey | tuple[OrderKey, ...]]
    ) -> QueryT:
        """Return a query of all objects in an order, see Query.order_by()."""
        return self.query().order_by(key)

    def limit(self, count: int) -> QueryT:
        """Return a query of at most count objects."""
        return self.query().limit(count)

    async def count(self) -> int:
        """Return the number of objects the user may see."""
        return await self.query().count()

    async def exists(self) -> bool:
        """Return whether the user may see at least one object."""
        return await self.query().exists()

    async def first(self) -> ModelT | None:
        """Return the first object, or None if there is none."""
        result: ModelT | None = await self.query().first()
        return result

    async def to_list(self) -> list[ModelT]:
        """Return all objects the user may see."""
        result: list[ModelT] = await self.query().to_list()
        return result

    def __aiter__(self) -> AsyncIterator[ModelT]:
        """Iterate over all objects the user may see."""
        iterator: AsyncIterator[ModelT] = aiter(self.query())
        return iterator


class NamedObjectsResource[ModelT: PaperlessEntity, FieldsT: NamedObjectFields](
    QueryResource[ModelT, FieldsT, Query[ModelT, FieldsT]]
):
    """Base class of a collection of named objects, such as tags."""

    @override
    def _new_query(self, endpoint: Endpoint[ModelT, FieldsT]) -> Query[ModelT, FieldsT]:
        """Return a query of all objects of an endpoint."""
        return Query(endpoint)


class TagsResource(NamedObjectsResource[Tag, TagFields]):
    """Endpoints below /api/tags/."""

    _path = "tags/"
    _model = Tag
    _fields = TagFields()


class CorrespondentsResource(NamedObjectsResource[Correspondent, NamedObjectFields]):
    """Endpoints below /api/correspondents/."""

    _path = "correspondents/"
    _model = Correspondent
    _fields = NamedObjectFields()


class DocumentTypesResource(NamedObjectsResource[DocumentType, NamedObjectFields]):
    """Endpoints below /api/document_types/."""

    _path = "document_types/"
    _model = DocumentType
    _fields = NamedObjectFields()


class CustomFieldsResource(NamedObjectsResource[CustomField, NamedObjectFields]):
    """Endpoints below /api/custom_fields/.

    Listing the fields needs the permission to view custom fields.
    """

    _path = "custom_fields/"
    _model = CustomField
    _fields = NamedObjectFields()


class DocumentsResource(QueryResource[Document, DocumentFields, DocumentQuery]):
    """Endpoints below /api/documents/."""

    _path = "documents/"
    _model = Document
    _fields = DocumentFields()
    _response_fields = DOCUMENT_FIELDS

    @override
    def _new_query(self, endpoint: Endpoint[Document, DocumentFields]) -> DocumentQuery:
        """Return a query of all documents."""
        return DocumentQuery(endpoint)

    def search(self, text: str) -> DocumentQuery:
        """Return a query of the documents the full-text search finds."""
        return self.query().search(text)

    def search_title(self, text: str) -> DocumentQuery:
        """Return a query of the documents whose title the search finds."""
        return self.query().search_title(text)

    def more_like(self, document: int | Document) -> DocumentQuery:
        """Return a query of the documents similar to a document."""
        return self.query().more_like(document)

    async def get(self, document_id: int) -> Document:
        """Return one document. Raises PaperlessNotFoundError if it is unknown."""
        return await self._transport.get_model(
            Document, f"documents/{document_id}/", query={"fields": DOCUMENT_FIELDS}
        )

    async def update(
        self,
        document_id: int,
        *,
        title: str | None = None,
        tags: Collection[int] | None = None,
        custom_fields: Iterable[CustomFieldInstance] | None = None,
        remove_inbox_tags: bool = False,
    ) -> Document:
        """Change fields of a document and return the changed document.

        Only the given fields are sent; None leaves a field unchanged.
        tags replaces all tags of the document. custom_fields replaces all
        custom fields of the document: fields that are left out are removed
        from it. Their values are sent as JSON, so a date is an ISO date text.
        The server checks all given values again, so for example a document
        link to a document the user may not change is rejected.
        remove_inbox_tags removes every inbox tag and its child tags on the
        server, except inbox tags that tags adds. Needs the permission to
        change the document.

        Raises ValueError if nothing would change.
        """
        body: dict[str, Any] = {}
        if title is not None:
            body["title"] = title
        if tags is not None:
            body["tags"] = list(tags)
        if custom_fields is not None:
            body["custom_fields"] = [
                {"field": instance.field, "value": instance.value}
                for instance in custom_fields
            ]
        if remove_inbox_tags:
            body["remove_inbox_tags"] = True
        if not body:
            msg = "No field to update"
            raise ValueError(msg)
        # The server ignores written fields that are missing from "fields",
        # such as the write-only remove_inbox_tags, so they are added to it.
        written = [name for name in body if name not in DOCUMENT_FIELD_NAMES]
        response = await self._transport.request(
            "PATCH",
            f"documents/{document_id}/",
            query={"fields": ",".join([DOCUMENT_FIELDS, *written])},
            json_body=body,
        )
        return parse_model(Document, response.json())

    async def next_asn(self) -> int:
        """Return the next free archive serial number."""
        data = await self._transport.get_json("documents/next_asn/")
        if isinstance(data, bool) or not isinstance(data, int):
            msg = f"Expected an integer for the next ASN, got {data!r}"
            raise PaperlessResponseError(msg)
        return data
