"""Lazy queries of the Paperless-ngx client, such as client.documents.where().

A query only describes which objects to fetch. Nothing is requested until
it is awaited through count(), exists(), first() or to_list(), or iterated
with ``async for``. Every method that changes a query returns a new one.
"""

from collections.abc import AsyncGenerator, AsyncIterator, Callable, Iterable, Sequence
from contextlib import aclosing
import copy
from dataclasses import dataclass
from datetime import date
from itertools import batched
from typing import Any, Final, Literal, Protocol, Self, override

from ._transport import Query as QueryParams, QueryValue, Transport
from .bulk import UNSET, BulkOperation, BulkResult, Unset, run_bulk_operations
from .const import DEFAULT_PAGE_SIZE
from .exceptions import PaperlessResponseError
from .fields import (
    Condition,
    DocumentFields,
    Filter,
    Ordering,
    SortableField,
    compile_conditions,
)
from .models import (
    Correspondent,
    CustomField,
    Document,
    DocumentType,
    HasId,
    JsonValue,
    PaperlessEntity,
    Tag,
    custom_field_json,
    id_of,
    parse_model,
)

# Objects per page when only the IDs of the matches are requested.
ID_PAGE_SIZE: Final = 10_000

BULK_EDIT_PATH: Final = "documents/bulk_edit/"
BULK_DELETE_PATH: Final = "documents/delete/"

type OrderKey = Ordering | SortableField


class SupportsItems[KeyT, ValueT](Protocol):
    """A mapping that is only read through items(), such as a dict.

    Unlike Mapping, it is covariant in its keys, so a dict keyed by IDs or
    by custom fields fits a parameter that takes both.
    """

    def items(self) -> Iterable[tuple[KeyT, ValueT]]:
        """Return the keys and values."""


type CustomFieldValues = SupportsItems[int | CustomField, JsonValue | date]


@dataclass(frozen=True, kw_only=True, slots=True)
class Endpoint[ModelT: PaperlessEntity, FieldsT]:
    """A list endpoint that queries fetch objects from."""

    transport: Transport
    path: str
    model: type[ModelT]
    # Passed to the lambdas of where() and order_by().
    fields: FieldsT
    # Value of the "fields" parameter that limits the response to the fields
    # of the model, or None if the endpoint does not support the parameter.
    response_fields: str | None = None


@dataclass(frozen=True, kw_only=True, slots=True)
class _Page:
    """A page of a list endpoint."""

    count: int | None
    has_next: bool
    results: list[Any]


class Query[ModelT: PaperlessEntity, FieldsT]:
    """A lazy query of the objects of a collection.

    Build it with where(), order_by() and limit(), then fetch the objects
    with to_list(), first(), count() or exists(), or iterate over them with
    ``async for``.
    """

    __slots__ = ("_conditions", "_endpoint", "_limit", "_ordering")

    def __init__(self, endpoint: Endpoint[ModelT, FieldsT]) -> None:
        """Initialize a query of all objects of an endpoint."""
        self._endpoint = endpoint
        self._conditions: tuple[Condition, ...] = ()
        self._ordering: tuple[Ordering, ...] = ()
        self._limit: int | None = None

    def _replace(self, **changes: Any) -> Self:
        """Return a copy of the query with other attribute values."""
        query = copy.copy(self)
        for name, value in changes.items():
            setattr(query, name, value)
        return query

    def where(self, predicate: Callable[[FieldsT], Condition]) -> Self:
        """Return a query of the objects that also meet a condition.

        The predicate gets the fields of the model and returns a condition,
        for example ``lambda d: d.correspondent == 5``. Raises ValueError if
        the condition contradicts an earlier one.
        """
        # Checked at runtime, since callers do not have to be type checked.
        condition: object = predicate(self._endpoint.fields)
        if not isinstance(condition, Condition):
            msg = (
                "where() needs a condition such as lambda d: d.id == 1, "
                f"got {condition!r}"
            )
            raise TypeError(msg)
        conditions = (*self._conditions, condition)
        compile_conditions(conditions)
        return self._replace(_conditions=conditions)

    def order_by(
        self, key: Callable[[FieldsT], OrderKey | tuple[OrderKey, ...]]
    ) -> Self:
        """Return a query sorted by one or more fields.

        The key gets the fields of the model and returns a field, which
        sorts in ascending order, a sort order such as
        ``lambda d: d.created.desc()``, or a tuple of them. It replaces an
        earlier sort order.
        """
        keys: object = key(self._endpoint.fields)
        ordering: list[Ordering] = []
        items: tuple[object, ...] = keys if isinstance(keys, tuple) else (keys,)
        for item in items:
            if isinstance(item, SortableField):
                ordering.append(item.asc())
            elif isinstance(item, Ordering):
                ordering.append(item)
            else:
                msg = f"Cannot sort by {item!r}"
                raise TypeError(msg)
        if len(ordering) > 1 and any(item.exclusive for item in ordering):
            msg = (
                "Paperless-ngx sorts by a custom field only as the only sort key, "
                f"got {', '.join(map(str, ordering))}"
            )
            raise ValueError(msg)
        return self._replace(_ordering=tuple(ordering))

    def limit(self, count: int) -> Self:
        """Return a query of at most count objects."""
        value: object = count
        if isinstance(value, bool) or not isinstance(value, int):
            msg = f"Expected a whole number, got {value!r}"
            raise TypeError(msg)
        if count < 0:
            msg = f"Expected a count of zero or more, got {count}"
            raise ValueError(msg)
        if self._limit is not None:
            count = min(count, self._limit)
        return self._replace(_limit=count)

    def _filters(self) -> list[Filter]:
        """Return the query parameters of all conditions."""
        return [item for condition in self._conditions for item in condition.filters]

    def _id_page_size(self) -> int:
        """Return how many IDs to request per page."""
        return ID_PAGE_SIZE

    def _params(self) -> dict[str, QueryValue] | None:
        """Return the query parameters, or None if no object can match."""
        if (conditions := compile_conditions(self._conditions)) is None:
            return None
        params: dict[str, QueryValue] = dict(conditions)
        if self._ordering:
            params["ordering"] = [str(item) for item in self._ordering]
        return params

    async def count(self) -> int:
        """Return the number of matching objects, without fetching them."""
        if (params := self._params()) is None or self._limit == 0:
            return 0
        if any(item.repeats for item in self._filters()):
            # The server counts such objects more than once.
            return len(await self._ids(params, self._limit))
        page = await self._fetch_page(params, page=1, page_size=1, ids_only=True)
        if page.count is None:
            msg = f"Expected the number of objects from {self._endpoint.path}"
            raise PaperlessResponseError(msg)
        return page.count if self._limit is None else min(page.count, self._limit)

    async def exists(self) -> bool:
        """Return whether at least one object matches."""
        return await self.limit(1).count() > 0

    async def first(self) -> ModelT | None:
        """Return the first matching object, or None if there is none."""
        async with aclosing(self.limit(1).iterate()) as objects:
            async for item in objects:
                return item
        return None

    async def to_list(self) -> list[ModelT]:
        """Return all matching objects."""
        return [item async for item in self.iterate()]

    def __aiter__(self) -> AsyncIterator[ModelT]:
        """Iterate over the matching objects."""
        return self.iterate()

    async def iterate(self) -> AsyncGenerator[ModelT]:
        """Yield the matching objects, fetching them in pages.

        Every object is yielded once, even if objects are added, changed or
        deleted meanwhile. If the matches fill more than one page and the
        endpoint can leave out fields, the IDs of all matches are fetched
        after the first page and the other objects by their IDs. Changing
        the objects during the iteration, so that they no longer match,
        therefore cannot skip other objects. Objects deleted meanwhile are
        left out.
        """
        params = self._params()
        limit = self._limit
        if params is None or limit == 0:
            return
        endpoint = self._endpoint
        page_size = (
            DEFAULT_PAGE_SIZE if limit is None else min(limit, DEFAULT_PAGE_SIZE)
        )
        seen: set[int] = set()
        number = 1
        while True:
            page = await self._fetch_page(params, page=number, page_size=page_size)
            known = len(seen)
            for item in page.results:
                model = parse_model(endpoint.model, item, transport=endpoint.transport)
                # Without the IDs, an object added while the pages are
                # fetched moves the others, so one can show up twice.
                if model.id in seen:
                    continue
                seen.add(model.id)
                yield model
                if limit is not None and len(seen) >= limit:
                    return
            # A page without new objects ends the loop even if the server
            # claims there is another one, so it cannot run forever.
            if not page.has_next or len(seen) == known:
                return
            if endpoint.response_fields is not None:
                break
            number += 1

        ids = [item for item in await self._ids(params, limit) if item not in seen]
        if limit is not None:
            ids = ids[: limit - len(seen)]
        for chunk in batched(ids, DEFAULT_PAGE_SIZE, strict=False):
            page = await self._fetch_page(
                {"id__in": chunk}, page=1, page_size=len(chunk)
            )
            models = {
                model.id: model
                for model in (
                    parse_model(endpoint.model, item, transport=endpoint.transport)
                    for item in page.results
                )
            }
            for object_id in chunk:
                if (found := models.get(object_id)) is not None:
                    yield found

    async def _ids(self, params: QueryParams, limit: int | None) -> list[int]:
        """Return the IDs of the first limit or all matching objects."""
        ids: dict[int, None] = {}
        page_size = self._id_page_size()
        if limit is not None:
            page_size = min(limit, page_size)
        number = 1
        while True:
            page = await self._fetch_page(
                params, page=number, page_size=page_size, ids_only=True
            )
            known = len(ids)
            for item in page.results:
                object_id = item.get("id") if isinstance(item, dict) else None
                if isinstance(object_id, bool) or not isinstance(object_id, int):
                    msg = (
                        f"Expected an object with an ID from {self._endpoint.path}, "
                        f"got {item!r:.100}"
                    )
                    raise PaperlessResponseError(msg)
                ids[object_id] = None
            if (
                (limit is not None and len(ids) >= limit)
                or not page.has_next
                or len(ids) == known
            ):
                return list(ids)[:limit]
            number += 1

    async def _fetch_page(
        self,
        params: QueryParams,
        *,
        page: int,
        page_size: int,
        ids_only: bool = False,
    ) -> _Page:
        """Request a page of the endpoint and check its structure.

        ids_only requests only the IDs if the endpoint can leave out fields.
        """
        endpoint = self._endpoint
        fields = endpoint.response_fields
        if ids_only and fields is not None:
            fields = "id"
        data = await endpoint.transport.get_json(
            endpoint.path,
            query={**params, "fields": fields, "page": page, "page_size": page_size},
        )
        if not isinstance(data, dict) or not isinstance(
            results := data.get("results"), list
        ):
            msg = f"Expected a page of results from {endpoint.path}, got {data!r:.100}"
            raise PaperlessResponseError(msg)
        count = data.get("count")
        return _Page(
            count=None
            if isinstance(count, bool) or not isinstance(count, int)
            else count,
            has_next=data.get("next") is not None,
            results=results,
        )


class DocumentQuery(Query[Document, DocumentFields]):
    """A lazy query of documents, with the full-text search of Paperless-ngx.

    update() and delete() change all matching documents on the server
    without loading them.
    """

    __slots__ = ("_search",)

    def __init__(self, endpoint: Endpoint[Document, DocumentFields]) -> None:
        """Initialize a query of all documents."""
        super().__init__(endpoint)
        self._search: tuple[str, str] | None = None

    def search(self, text: str) -> Self:
        """Return a query of the documents that the full-text search finds."""
        return self._with_search("text", text)

    def search_title(self, text: str) -> Self:
        """Return a query of the documents whose title the search finds."""
        return self._with_search("title_search", text)

    def more_like(self, document: int | Document) -> Self:
        """Return a query of the documents similar to a document."""
        return self._with_search("more_like_id", str(id_of(document)))

    def _with_search(self, name: str, value: object) -> Self:
        """Return a copy of the query with a full-text search."""
        if not isinstance(value, str):
            msg = f"Expected a search text, got {value!r}"
            raise TypeError(msg)
        if not value.strip():
            msg = "The search text is empty"
            raise ValueError(msg)
        if self._search is not None:
            msg = (
                "Paperless-ngx supports only one of search(), search_title() "
                "and more_like() per query"
            )
            raise ValueError(msg)
        return self._replace(_search=(name, value))

    @override
    def _id_page_size(self) -> int:
        """Return how many IDs to request per page.

        Paperless-ngx highlights the matches of a search on every page, so
        the pages of a search stay small.
        """
        return super()._id_page_size() if self._search is None else DEFAULT_PAGE_SIZE

    @override
    def _params(self) -> dict[str, QueryValue] | None:
        """Return the query parameters, with the full-text search."""
        params = super()._params()
        if params is not None and self._search is not None:
            name, value = self._search
            params[name] = value
        return params

    async def update(
        self,
        *,
        correspondent: int | Correspondent | Literal[Unset.UNSET] | None = UNSET,
        document_type: int | DocumentType | Literal[Unset.UNSET] | None = UNSET,
        storage_path: int | Literal[Unset.UNSET] | None = UNSET,
        add_tags: Iterable[int | Tag] = (),
        remove_tags: Iterable[int | Tag] = (),
        set_custom_fields: CustomFieldValues | None = None,
        remove_custom_fields: Iterable[int | CustomField] = (),
        wait: bool = True,
        all_documents: bool = False,
    ) -> BulkResult:
        """Change all matching documents on the server, without loading them.

        correspondent, document_type and storage_path set the field to an
        object or its ID, None clears it. add_tags and remove_tags add and
        remove tags. set_custom_fields adds custom fields with their values,
        or changes the values; a date becomes an ISO date text.
        remove_custom_fields removes custom fields.

        The IDs of the matching documents are fetched first, so a query with
        limit() changes only that many documents. Each kind of change is a
        bulk edit of its own, sent in the order of the parameters. They are
        not atomic: if one fails, the earlier ones stay. Since
        Paperless-ngx 3.5 the server runs each bulk edit as a task; update()
        waits until it has finished and raises PaperlessTaskError if it
        failed. With wait=False it returns as soon as the tasks are queued.

        Raises ValueError if nothing is changed, if a tag or custom field is
        both added and removed, or if the query has no condition, search or
        limit, unless all_documents is True. The server rejects a bulk edit
        with PaperlessForbiddenError if the user may not change every
        matching document, and with PaperlessValidationError if one of them
        was deleted after the IDs were fetched. Waiting needs the permission
        to view tasks; without it, PaperlessForbiddenError has a note that
        names the queued task.
        """
        operations = [
            BulkOperation(
                name=f"set_{name}",
                path=BULK_EDIT_PATH,
                body={
                    "method": f"set_{name}",
                    "parameters": {name: None if value is None else id_of(value)},
                },
            )
            for name, value in (
                ("correspondent", correspondent),
                ("document_type", document_type),
                ("storage_path", storage_path),
            )
            if not isinstance(value, Unset)
        ]
        added = _unique_ids(add_tags)
        removed = _unique_ids(remove_tags)
        _check_disjoint("tag", added, removed)
        if added or removed:
            operations.append(
                BulkOperation(
                    name="modify_tags",
                    path=BULK_EDIT_PATH,
                    body={
                        "method": "modify_tags",
                        "parameters": {"add_tags": added, "remove_tags": removed},
                    },
                )
            )
        values = _custom_field_values(set_custom_fields or {})
        removed = _unique_ids(remove_custom_fields)
        _check_disjoint("custom field", list(values), removed)
        if values or removed:
            operations.append(
                BulkOperation(
                    name="modify_custom_fields",
                    path=BULK_EDIT_PATH,
                    body={
                        "method": "modify_custom_fields",
                        "parameters": {
                            # JSON object keys are texts.
                            "add_custom_fields": {
                                str(field_id): value
                                for field_id, value in values.items()
                            },
                            "remove_custom_fields": removed,
                        },
                    },
                )
            )
        if not operations:
            msg = "update() needs at least one change"
            raise ValueError(msg)
        return await self._run_bulk(operations, wait=wait, all_documents=all_documents)

    async def delete(
        self, *, wait: bool = True, all_documents: bool = False
    ) -> BulkResult:
        """Move all matching documents to the trash, without loading them.

        The IDs of the matching documents are fetched first, so a query with
        limit() deletes only that many documents. Since Paperless-ngx 3.5
        the server deletes them in a task; delete() waits until it has
        finished, unless wait is False, see update().

        Raises ValueError if the query has no condition, search or limit,
        unless all_documents is True. Errors of the server are the same as
        for update().
        """
        return await self._run_bulk(
            [BulkOperation(name="delete", path=BULK_DELETE_PATH)],
            wait=wait,
            all_documents=all_documents,
        )

    async def _run_bulk(
        self, operations: Sequence[BulkOperation], *, wait: bool, all_documents: bool
    ) -> BulkResult:
        """Send bulk edits for the IDs of the matching documents."""
        params = self._params()
        restricted = (
            params is None
            or self._limit is not None
            or any(name != "ordering" for name in params)
        )
        if not restricted and not all_documents:
            msg = (
                "The query has no condition and would change every document; "
                "pass all_documents=True if that is intended"
            )
            raise ValueError(msg)
        if params is None or self._limit == 0:
            return BulkResult()
        # IDs instead of the filters of the query: the server would apply
        # every bulk edit to the documents that match at that time, and
        # Paperless-ngx before 3.6 ignores filters it cannot parse.
        if not (ids := await self._ids(params, self._limit)):
            return BulkResult()
        return await run_bulk_operations(
            self._endpoint.transport, operations, ids, wait=wait
        )


def _unique_ids(items: Iterable[int | HasId]) -> list[int]:
    """Return the IDs of objects without duplicates, in their order."""
    return list(dict.fromkeys(id_of(item) for item in items))


def _check_disjoint(kind: str, added: Iterable[int], removed: Iterable[int]) -> None:
    """Raise ValueError if an object is both added and removed."""
    if both := sorted(set(added) & set(removed)):
        msg = f"Cannot add and remove the same {kind}: {both}"
        raise ValueError(msg)


def _custom_field_values(values: CustomFieldValues) -> dict[int, JsonValue]:
    """Return the values of custom fields by field ID, as they are sent."""
    result: dict[int, JsonValue] = {}
    for field, value in values.items():
        field_id = id_of(field)
        if field_id in result:
            msg = f"Custom field {field_id} is set twice"
            raise ValueError(msg)
        result[field_id] = custom_field_json(value)
    return result
