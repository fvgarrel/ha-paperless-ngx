"""Endpoint groups of the Paperless-ngx client, such as client.documents."""

# The builtins prefix keeps annotations from resolving to the list() methods.
import builtins
from collections.abc import AsyncIterator, Collection, Iterable, Sequence
import dataclasses
from typing import Any, ClassVar, Final

from ._transport import Query, Transport, parse_model
from .const import DEFAULT_PAGE_SIZE
from .exceptions import PaperlessResponseError
from .models import (
    Correspondent,
    CustomField,
    CustomFieldInstance,
    Document,
    DocumentType,
    PaperlessModel,
    Tag,
)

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

    async def _iter_pages[ModelT: PaperlessModel](
        self,
        model: type[ModelT],
        path: str,
        query: Query | None = None,
        *,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> AsyncIterator[ModelT]:
        """Yield the objects of all pages of a list endpoint.

        Pages are requested by number until the server reports no next page.
        The absolute URL in "next" is not followed, because behind a reverse
        proxy it can point to the wrong host or scheme.
        """
        page = 1
        while True:
            data = await self._transport.get_json(
                path, query={**(query or {}), "page": page, "page_size": page_size}
            )
            if not isinstance(data, dict) or not isinstance(
                results := data.get("results"), list
            ):
                msg = f"Expected a page of results from {path}, got {data!r:.100}"
                raise PaperlessResponseError(msg)
            for item in results:
                yield parse_model(model, item)
            # An empty page ends the loop even if the server claims there is
            # another one, so a broken server cannot make it run forever.
            if data.get("next") is None or not results:
                return
            page += 1


class NamedObjectsResource[ModelT: PaperlessModel](Resource):
    """Base class of a collection of named objects, such as tags."""

    _path: ClassVar[str]
    _model: type[ModelT]

    async def list(self, ids: Iterable[int] | None = None) -> builtins.list[ModelT]:
        """Return the objects the user may see, or only those with the given IDs.

        IDs of objects that do not exist or that the user may not see are
        left out of the result.
        """
        query: dict[str, Any] = {}
        if ids is not None:
            if not (wanted := sorted(set(ids))):
                return []
            query["id__in"] = wanted
        return [item async for item in self._iter_pages(self._model, self._path, query)]


class TagsResource(NamedObjectsResource[Tag]):
    """Endpoints below /api/tags/."""

    _path = "tags/"
    _model = Tag


class CorrespondentsResource(NamedObjectsResource[Correspondent]):
    """Endpoints below /api/correspondents/."""

    _path = "correspondents/"
    _model = Correspondent


class DocumentTypesResource(NamedObjectsResource[DocumentType]):
    """Endpoints below /api/document_types/."""

    _path = "document_types/"
    _model = DocumentType


class CustomFieldsResource(NamedObjectsResource[CustomField]):
    """Endpoints below /api/custom_fields/."""

    _path = "custom_fields/"
    _model = CustomField


class DocumentsResource(Resource):
    """Endpoints below /api/documents/."""

    async def list(
        self,
        *,
        is_in_inbox: bool | None = None,
        ordering: str | Sequence[str] | None = None,
    ) -> builtins.list[Document]:
        """Return the documents the user may see, from all pages.

        is_in_inbox limits the result to documents with (True) or without
        (False) an inbox tag. ordering is one or more field names such as
        "-added"; a leading minus sorts in descending order. End it with a
        unique field such as "-id", so the order of the pages is stable.
        """
        query: Query = {
            "fields": DOCUMENT_FIELDS,
            "is_in_inbox": is_in_inbox,
            "ordering": ordering,
        }
        documents: dict[int, Document] = {}
        async for document in self._iter_pages(Document, "documents/", query):
            # A document added while the pages are fetched moves the others
            # to the next page, so one can show up twice.
            documents.setdefault(document.id, document)
        return builtins.list(documents.values())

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
            body["tags"] = builtins.list(tags)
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
