"""Tests for running queries against the mock Paperless-ngx server."""

from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
import json
from typing import Any

from aiopaperless import (
    Correspondent,
    CustomFieldInstance,
    Document,
    DocumentQuery,
    NamedObjectsResource,
    PaperlessClient,
    PaperlessForbiddenError,
    PaperlessResponseError,
    Tag,
    TagFields,
)
from conftest import MockPaperless, RecordedRequest, Reply, load_fixture
import pytest

DOCUMENT_FIELDS = (
    "id,title,tags,correspondent,document_type,created,added,"
    "archive_serial_number,original_file_name,custom_fields,user_can_change"
)
CET = timezone(timedelta(hours=1))


def _page(
    results: list[Any], *, count: int | None = None, next_page: str | None = None
) -> dict[str, Any]:
    """Return a page of a list endpoint."""
    return {
        "count": len(results) if count is None else count,
        "next": next_page,
        "previous": None,
        "results": results,
    }


def _document(document_id: int) -> dict[str, Any]:
    """Return a document as the server sends it."""
    return {
        "id": document_id,
        "correspondent": None,
        "document_type": None,
        "title": f"Document {document_id}",
        "tags": [1],
        "created": "2026-12-12",
        "added": "2026-12-12T17:07:15.026856+01:00",
        "archive_serial_number": None,
        "original_file_name": f"{document_id}.pdf",
        "user_can_change": True,
        "custom_fields": [],
    }


class DocumentServer:
    """Answers the document list endpoint like Paperless-ngx.

    matches holds the IDs of the documents that meet the filters of the
    query, in its order; the filters themselves are not evaluated. Requests
    with id__in look the documents up by ID, ignoring the matches. Pages and
    "fields=id" are handled like the server does.
    """

    def __init__(self, ids: list[int]) -> None:
        """Initialize the server with matching documents."""
        self.documents = {document_id: _document(document_id) for document_id in ids}
        self.matches = list(ids)
        # Deleted before the next request by ID is answered.
        self.delete_before_fetch: set[int] = set()

    def __call__(self, request: RecordedRequest) -> Reply:
        """Return a page of documents."""
        query = request.query
        if "id__in" in query:
            for item in self.delete_before_fetch:
                self.documents.pop(item, None)
            wanted = [int(item) for item in query["id__in"].split(",")]
            # The server does not keep the order of the IDs.
            results = [
                self.documents[item]
                for item in sorted(wanted)
                if item in self.documents
            ]
        else:
            results = [
                self.documents[item] for item in self.matches if item in self.documents
            ]
        page, size = int(query["page"]), int(query["page_size"])
        chunk = results[(page - 1) * size : page * size]
        if query.get("fields") == "id":
            chunk = [{"id": item["id"]} for item in chunk]
        next_page = "https://x/?page=next" if page * size < len(results) else None
        body = _page(chunk, count=len(results), next_page=next_page)
        return Reply(body=json.dumps(body).encode())


@pytest.fixture
def small_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fetch two objects per page and two IDs per page of IDs."""
    monkeypatch.setattr("aiopaperless.query.DEFAULT_PAGE_SIZE", 2)
    monkeypatch.setattr("aiopaperless.query.ID_PAGE_SIZE", 2)


async def test_query_one_page(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """Filters, sort order and fields are sent; one page needs one request."""
    paperless.reply(
        "/api/documents/", load_fixture("paperless_3_6_documents_page_2.json")
    )

    documents = (
        await client.documents.where(lambda d: d.is_in_inbox)
        .where(lambda d: (d.correspondent == 1) & d.tags.contains(3))
        .where(lambda d: d.added >= datetime(2026, 12, 1, 8, tzinfo=CET))
        .order_by(lambda d: (d.added.desc(), d.id))
        .to_list()
    )

    assert documents == [
        Document(
            id=1,
            title="Electricity bill December",
            tags=[1, 2, 3],
            correspondent=1,
            document_type=1,
            created=date(2026, 12, 1),
            added=datetime(2026, 12, 12, 17, 7, 13, 504692, tzinfo=CET),
            archive_serial_number=42,
            original_file_name="strom.txt",
            custom_fields=[],
            user_can_change=True,
        )
    ]
    [request] = paperless.requests
    assert request.query == {
        "is_in_inbox": "true",
        "correspondent__id": "1",
        "tags__id__all": "3",
        "added__gte": "2026-12-01T08:00:00+01:00",
        "ordering": "-added,id",
        "fields": DOCUMENT_FIELDS,
        "page": "1",
        "page_size": "100",
    }


async def test_resource_is_query_of_all(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """A resource works like a query without conditions."""
    paperless.reply("/api/documents/", _page([_document(2), _document(1)]))

    assert [document.id async for document in client.documents] == [2, 1]
    assert [document.id for document in await client.documents.to_list()] == [2, 1]
    first = await client.documents.first()
    assert first is not None
    assert first.id == 2
    assert await client.documents.count() == 2
    assert await client.documents.exists()
    assert [doc.id for doc in await client.documents.limit(1).to_list()] == [2]
    assert await client.documents.order_by(lambda d: d.title).to_list()
    assert paperless.requests[0].query == {
        "fields": DOCUMENT_FIELDS,
        "page": "1",
        "page_size": "100",
    }
    # first(), exists() and limit(1) need one object, count() only the count.
    assert [request.query["page_size"] for request in paperless.requests[2:6]] == [
        "1",
        "1",
        "1",
        "1",
    ]
    assert paperless.requests[3].query["fields"] == "id"
    assert paperless.requests[6].query["ordering"] == "title"


async def test_query_is_immutable(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """Methods that change a query return a new one."""
    paperless.reply("/api/documents/", _page([]))
    inbox = client.documents.where(lambda d: d.is_in_inbox)

    inbox.where(lambda d: d.correspondent == 1).order_by(lambda d: d.id).limit(5)
    await inbox.to_list()

    [request] = paperless.requests
    assert request.query == {
        "is_in_inbox": "true",
        "fields": DOCUMENT_FIELDS,
        "page": "1",
        "page_size": "100",
    }


@pytest.mark.usefixtures("small_pages")
async def test_query_pages_by_ids(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """After the first page, the IDs of all matches are fetched at once."""
    server = DocumentServer([5, 4, 3, 2, 1])
    paperless.handle("/api/documents/", server)

    documents = await client.documents.where(lambda d: d.is_in_inbox).to_list()

    assert [document.id for document in documents] == [5, 4, 3, 2, 1]
    assert [request.query for request in paperless.requests] == [
        {
            "is_in_inbox": "true",
            "fields": DOCUMENT_FIELDS,
            "page": "1",
            "page_size": "2",
        },
        # The IDs, two per page in this test.
        {"is_in_inbox": "true", "fields": "id", "page": "1", "page_size": "2"},
        {"is_in_inbox": "true", "fields": "id", "page": "2", "page_size": "2"},
        {"is_in_inbox": "true", "fields": "id", "page": "3", "page_size": "2"},
        # The other documents by ID, without the filters.
        {"id__in": "3,2", "fields": DOCUMENT_FIELDS, "page": "1", "page_size": "2"},
        {"id__in": "1", "fields": DOCUMENT_FIELDS, "page": "1", "page_size": "1"},
    ]


async def test_query_parses_real_pages(
    client: PaperlessClient, paperless: MockPaperless, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pages of Paperless-ngx 3.6 parse, with custom fields without a value."""
    monkeypatch.setattr("aiopaperless.query.DEFAULT_PAGE_SIZE", 2)
    paperless.reply(
        "/api/documents/", load_fixture("paperless_3_6_documents_page_1.json")
    )
    paperless.then("/api/documents/", _page([{"id": 3}, {"id": 2}, {"id": 1}]))
    paperless.then(
        "/api/documents/", load_fixture("paperless_3_6_documents_page_2.json")
    )

    documents = await client.documents.where(lambda d: d.is_in_inbox).to_list()

    assert [document.id for document in documents] == [3, 2, 1]
    assert documents[1].custom_fields == [
        CustomFieldInstance(field=2, value="EUR89.90"),
        CustomFieldInstance(field=1, value=None),
    ]
    assert paperless.requests[2].query["id__in"] == "1"


async def test_query_sends_search_and_order_with_ids(
    client: PaperlessClient, paperless: MockPaperless, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pages of IDs keep the search and the order; fetches by ID do not need them.

    Paperless-ngx highlights the matches of a search on every page, so a
    search requests the IDs in small pages.
    """
    monkeypatch.setattr("aiopaperless.query.DEFAULT_PAGE_SIZE", 2)
    monkeypatch.setattr("aiopaperless.query.ID_PAGE_SIZE", 3)
    paperless.handle("/api/documents/", DocumentServer([4, 3, 2, 1]))

    searched = await (
        client.documents.search("bill").order_by(lambda d: d.created).to_list()
    )
    filtered = await client.documents.where(lambda d: d.is_in_inbox).to_list()

    assert [document.id for document in searched] == [4, 3, 2, 1]
    assert [document.id for document in filtered] == [4, 3, 2, 1]
    search = {"text": "bill", "ordering": "created"}
    assert [request.query for request in paperless.requests] == [
        {**search, "fields": DOCUMENT_FIELDS, "page": "1", "page_size": "2"},
        {**search, "fields": "id", "page": "1", "page_size": "2"},
        {**search, "fields": "id", "page": "2", "page_size": "2"},
        {"id__in": "2,1", "fields": DOCUMENT_FIELDS, "page": "1", "page_size": "2"},
        {
            "is_in_inbox": "true",
            "fields": DOCUMENT_FIELDS,
            "page": "1",
            "page_size": "2",
        },
        {"is_in_inbox": "true", "fields": "id", "page": "1", "page_size": "3"},
        {"is_in_inbox": "true", "fields": "id", "page": "2", "page_size": "3"},
        {"id__in": "2,1", "fields": DOCUMENT_FIELDS, "page": "1", "page_size": "2"},
    ]


@pytest.mark.usefixtures("small_pages")
async def test_query_changes_during_iteration(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """Documents that stop matching during the iteration skip no others."""
    server = DocumentServer([5, 4, 3, 2, 1])
    paperless.handle("/api/documents/", server)
    seen: list[int] = []

    async for document in client.documents.where(lambda d: d.is_in_inbox):
        seen.append(document.id)
        # For example, the inbox tag is removed from the document.
        server.matches.remove(document.id)
        if document.id == 4:
            # A new document arrives and another one is deleted.
            server.documents[6] = _document(6)
            server.matches.insert(0, 6)
            del server.documents[2]

    assert seen == [5, 4, 6, 3, 1]


@pytest.mark.usefixtures("small_pages")
async def test_query_deleted_before_fetch(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """A document deleted after its ID was fetched is left out."""
    server = DocumentServer([5, 4, 3, 2, 1])
    server.delete_before_fetch = {2}
    paperless.handle("/api/documents/", server)

    documents = await client.documents.to_list()

    assert [document.id for document in documents] == [5, 4, 3, 1]


@pytest.mark.usefixtures("small_pages")
async def test_query_limit(client: PaperlessClient, paperless: MockPaperless) -> None:
    """A limit fetches only as many documents and IDs as needed."""
    server = DocumentServer([5, 4, 3, 2, 1])
    paperless.handle("/api/documents/", server)

    documents = await client.documents.limit(3).to_list()

    assert [document.id for document in documents] == [5, 4, 3]
    assert [request.query for request in paperless.requests] == [
        {"fields": DOCUMENT_FIELDS, "page": "1", "page_size": "2"},
        {"fields": "id", "page": "1", "page_size": "2"},
        {"fields": "id", "page": "2", "page_size": "2"},
        {"id__in": "3", "fields": DOCUMENT_FIELDS, "page": "1", "page_size": "1"},
    ]
    assert await client.documents.limit(3).count() == 3
    assert await client.documents.limit(10).limit(4).count() == 4


async def test_query_small_limit(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """A limit below the page size requests exactly that many documents."""
    paperless.handle("/api/documents/", DocumentServer([3, 2, 1]))

    documents = await client.documents.limit(2).to_list()

    assert [document.id for document in documents] == [3, 2]
    [request] = paperless.requests
    assert request.query["page_size"] == "2"


async def test_query_count_repeated_documents(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """Documents listed once per matching tag are counted once."""
    # Paperless-ngx lists document 3 twice, since two of its tags match.
    paperless.handle("/api/documents/", DocumentServer([3, 3, 2]))
    query = client.documents.where(lambda d: d.tags.name.contains("in"))

    assert await client.documents.count() == 3
    assert await query.count() == 2
    assert await query.limit(1).count() == 1
    assert [document.id for document in await query.to_list()] == [3, 2]
    assert paperless.requests[1].query == {
        "tags__name__icontains": "in",
        "fields": "id",
        "page": "1",
        "page_size": "10000",
    }


async def test_query_limit_zero(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """A limit of zero requests nothing."""
    query = client.documents.limit(0)

    assert await query.to_list() == []
    assert await query.count() == 0
    assert await query.first() is None
    assert paperless.requests == []


@pytest.mark.parametrize("count", [1.5, True, "3", None])
def test_query_limit_not_a_number(client: PaperlessClient, count: Any) -> None:
    """A limit must be a whole number."""
    with pytest.raises(TypeError, match="whole number"):
        client.documents.limit(count)


def test_query_negative_limit(client: PaperlessClient) -> None:
    """A limit must not be negative."""
    with pytest.raises(ValueError, match="count of zero or more"):
        client.documents.limit(-1)


async def test_query_matches_nothing(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """A condition that matches nothing requests nothing."""
    query = client.documents.where(lambda d: d.id.is_in())

    assert await query.to_list() == []
    assert await query.count() == 0
    assert not await query.exists()
    assert await query.first() is None
    assert paperless.requests == []


async def test_query_first_and_count(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """first() returns None without matches; count() reads the count."""
    paperless.reply("/api/documents/", _page([], count=0))

    query = client.documents.where(lambda d: d.title.contains("tax"))

    assert await query.first() is None
    assert await query.count() == 0
    assert not await query.exists()
    assert paperless.requests[1].query == {
        "title__icontains": "tax",
        "fields": "id",
        "page": "1",
        "page_size": "1",
    }


@pytest.mark.parametrize("count", [None, "3", True])
async def test_query_count_invalid(
    client: PaperlessClient, paperless: MockPaperless, count: object
) -> None:
    """A page without a valid count is an unexpected response."""
    paperless.reply(
        "/api/documents/",
        {"count": count, "next": None, "previous": None, "results": []},
    )

    with pytest.raises(PaperlessResponseError, match="number of objects"):
        await client.documents.count()


async def test_query_stops_at_empty_page(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """An empty page ends the query even if the server reports a next page."""
    paperless.reply("/api/documents/", _page([], next_page="https://x/?page=2"))

    assert await client.documents.to_list() == []
    assert len(paperless.requests) == 1


@pytest.mark.usefixtures("small_pages")
async def test_query_ids_stop_at_empty_page(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """An empty page of IDs ends the IDs even if the server reports more."""
    paperless.reply(
        "/api/documents/",
        _page([_document(3), _document(2)], next_page="https://x/?page=2"),
    )
    paperless.then("/api/documents/", _page([], next_page="https://x/?page=2"))

    documents = await client.documents.to_list()

    assert [document.id for document in documents] == [3, 2]
    assert len(paperless.requests) == 2


@pytest.mark.usefixtures("small_pages")
async def test_query_stops_at_repeated_page(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """A page without new objects ends the query, so it cannot run forever."""
    paperless.reply(
        "/api/correspondents/",
        _page(
            [{"id": 1, "name": "Bank"}, {"id": 2, "name": "City"}],
            next_page="https://x/?page=2",
        ),
    )

    correspondents = await client.correspondents.to_list()

    assert [correspondent.id for correspondent in correspondents] == [1, 2]
    assert len(paperless.requests) == 2


@pytest.mark.usefixtures("small_pages")
async def test_query_ids_stop_at_repeated_page(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """A page without new IDs ends the IDs, so they cannot run forever."""
    paperless.reply(
        "/api/documents/",
        _page([_document(3), _document(2)], next_page="https://x/?page=2"),
    )
    paperless.then(
        "/api/documents/", _page([{"id": 3}, {"id": 1}], next_page="https://x/")
    )
    paperless.then(
        "/api/documents/", _page([{"id": 1}, {"id": 3}], next_page="https://x/")
    )
    paperless.then("/api/documents/", _page([_document(1)]))

    documents = await client.documents.to_list()

    assert [document.id for document in documents] == [3, 2, 1]
    assert paperless.requests[3].query["id__in"] == "1"
    assert len(paperless.requests) == 4


@pytest.mark.parametrize(
    "payload",
    [[], {"count": 0}, {"results": None}],
    ids=["list", "missing_results", "null_results"],
)
async def test_query_invalid_page(
    client: PaperlessClient, paperless: MockPaperless, payload: object
) -> None:
    """A response that is not a page of results is an unexpected response."""
    paperless.reply("/api/documents/", payload)

    with pytest.raises(PaperlessResponseError, match="page of results"):
        await client.documents.to_list()


async def test_query_invalid_document(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """A document that does not parse is an unexpected response."""
    paperless.reply("/api/documents/", _page([{"id": 1, "title": "No tags"}]))

    with pytest.raises(PaperlessResponseError, match="Document"):
        await client.documents.to_list()


@pytest.mark.usefixtures("small_pages")
@pytest.mark.parametrize("item", [{"id": "1"}, {"id": True}, {}, 1])
async def test_query_invalid_id(
    client: PaperlessClient, paperless: MockPaperless, item: object
) -> None:
    """An entry without an ID in a page of IDs is an unexpected response."""
    paperless.reply(
        "/api/documents/",
        _page([_document(3), _document(2)], next_page="https://x/?page=2"),
    )
    paperless.then("/api/documents/", _page([item]))

    with pytest.raises(PaperlessResponseError, match="object with an ID"):
        await client.documents.to_list()


async def test_query_forbidden(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """Errors of the server are raised when the query runs."""
    paperless.reply(
        "/api/documents/",
        {"detail": "You do not have permission to perform this action."},
        status=403,
    )

    with pytest.raises(PaperlessForbiddenError):
        await client.documents.where(lambda d: d.is_in_inbox).count()


def test_where_needs_condition(client: PaperlessClient) -> None:
    """A lambda that returns no condition raises TypeError."""
    with pytest.raises(TypeError, match="where\\(\\) needs a condition"):
        client.documents.where(lambda d: d.title == "Bill")  # type: ignore[arg-type,return-value,comparison-overlap]


def test_where_conflict(client: PaperlessClient) -> None:
    """A condition that contradicts an earlier one raises at once."""
    query = client.documents.where(lambda d: d.is_in_inbox)

    with pytest.raises(ValueError, match="Conflicting conditions"):
        query.where(lambda d: ~d.is_in_inbox)


def test_order_by_needs_sortable_field(client: PaperlessClient) -> None:
    """Sorting by a field Paperless-ngx cannot sort by raises TypeError."""
    with pytest.raises(TypeError, match="Cannot sort by"):
        client.documents.order_by(lambda d: d.content)  # type: ignore[arg-type,return-value]


@pytest.mark.parametrize(
    ("build", "params"),
    [
        (lambda q: q.search("electricity bill"), {"text": "electricity bill"}),
        (lambda q: q.search_title("bill"), {"title_search": "bill"}),
        (lambda q: q.more_like(4), {"more_like_id": "4"}),
        (
            lambda q: q.where(lambda d: d.is_in_inbox).search("bill"),
            {"is_in_inbox": "true", "text": "bill"},
        ),
    ],
)
async def test_document_search(
    client: PaperlessClient,
    paperless: MockPaperless,
    build: Callable[[DocumentQuery], DocumentQuery],
    params: dict[str, str],
) -> None:
    """The full-text search is sent with the filters."""
    paperless.reply("/api/documents/", _page([]))

    await build(client.documents.query()).to_list()

    [request] = paperless.requests
    assert request.query == {
        **params,
        "fields": DOCUMENT_FIELDS,
        "page": "1",
        "page_size": "100",
    }


async def test_document_search_from_resource(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """The resource starts searches like a query."""
    paperless.reply("/api/documents/", _page([]))
    document = Document.from_dict(_document(7))

    await client.documents.search("bill").to_list()
    await client.documents.search_title("bill").to_list()
    await client.documents.more_like(document).to_list()

    assert [
        {key: value for key, value in request.query.items() if key != "fields"}
        for request in paperless.requests
    ] == [
        {"text": "bill", "page": "1", "page_size": "100"},
        {"title_search": "bill", "page": "1", "page_size": "100"},
        {"more_like_id": "7", "page": "1", "page_size": "100"},
    ]


def test_document_search_once(client: PaperlessClient) -> None:
    """Paperless-ngx supports only one full-text search per query."""
    with pytest.raises(ValueError, match="only one of"):
        client.documents.search("bill").more_like(3)


@pytest.mark.parametrize("text", ["", "  "])
def test_document_search_empty(client: PaperlessClient, text: str) -> None:
    """An empty search text raises ValueError."""
    with pytest.raises(ValueError, match="empty"):
        client.documents.search(text)


@pytest.mark.parametrize("text", [None, 4])
def test_document_search_not_a_text(client: PaperlessClient, text: Any) -> None:
    """A search text must be a text."""
    with pytest.raises(TypeError, match="Expected a search text"):
        client.documents.search_title(text)


@pytest.mark.parametrize("document", ["4", True])
def test_document_more_like_invalid(client: PaperlessClient, document: Any) -> None:
    """more_like() needs a document or its ID."""
    with pytest.raises(TypeError, match="Expected an ID"):
        client.documents.more_like(document)


async def test_tags_query(client: PaperlessClient, paperless: MockPaperless) -> None:
    """Tags are filtered by ID, name and parent, and sorted by name."""
    paperless.reply("/api/tags/", load_fixture("paperless_3_6_tags.json"))

    tags = (
        await client.tags.where(lambda t: t.id.is_in(3, 1, 2, 1))
        .where(lambda t: t.name.startswith("in") & t.is_root)
        .order_by(lambda t: t.name.desc())
        .to_list()
    )

    assert tags == [
        Tag(id=1, name="Inbox", is_inbox_tag=True),
        Tag(id=2, name="Inbox Partner", is_inbox_tag=True),
        Tag(id=3, name="Invoice", is_inbox_tag=False),
    ]
    [request] = paperless.requests
    assert request.query == {
        "id__in": "1,2,3",
        "name__istartswith": "in",
        "is_root": "true",
        "ordering": "-name",
        "page": "1",
        "page_size": "100",
    }


async def test_named_objects_pages(
    client: PaperlessClient, paperless: MockPaperless, small_pages: None
) -> None:
    """Endpoints without the fields parameter are fetched page by page.

    An object that moved to the next page while paging is listed once.
    """
    del small_pages
    paperless.reply(
        "/api/correspondents/",
        _page(
            [{"id": 1, "name": "Bank"}, {"id": 2, "name": "City"}],
            next_page="https://x/?page=2",
        ),
    )
    paperless.then(
        "/api/correspondents/",
        _page([{"id": 2, "name": "City"}, {"id": 3, "name": "Doctor"}]),
    )

    correspondents = await client.correspondents.to_list()

    assert correspondents == [
        Correspondent(id=1, name="Bank"),
        Correspondent(id=2, name="City"),
        Correspondent(id=3, name="Doctor"),
    ]
    assert [request.query for request in paperless.requests] == [
        {"page": "1", "page_size": "2"},
        {"page": "2", "page_size": "2"},
    ]


async def test_named_objects_limit(
    client: PaperlessClient, paperless: MockPaperless, small_pages: None
) -> None:
    """A limit stops paging once enough objects are fetched."""
    del small_pages
    paperless.reply(
        "/api/tags/",
        _page(
            [
                {"id": 1, "name": "A", "is_inbox_tag": False},
                {"id": 2, "name": "B", "is_inbox_tag": False},
            ],
            next_page="https://x/?page=2",
        ),
    )
    paperless.then("/api/tags/", _page([{"id": 3, "name": "C", "is_inbox_tag": False}]))

    tags = await client.tags.limit(3).to_list()

    assert [tag.id for tag in tags] == [1, 2, 3]
    assert len(paperless.requests) == 2


@pytest.mark.parametrize(
    "resource", ["tags", "correspondents", "document_types", "custom_fields"]
)
async def test_named_objects_by_ids(
    client: PaperlessClient, paperless: MockPaperless, resource: str
) -> None:
    """Named objects are filtered by ID; no IDs request nothing."""
    objects: NamedObjectsResource[Any, TagFields] = getattr(client, resource)
    paperless.reply(f"/api/{resource}/", _page([]))

    assert await objects.where(lambda o: o.id.is_in()).to_list() == []
    assert paperless.requests == []

    assert await objects.where(lambda o: o.id == 4).to_list() == []
    assert await objects.to_list() == []
    assert [request.query for request in paperless.requests] == [
        {"id": "4", "page": "1", "page_size": "100"},
        {"page": "1", "page_size": "100"},
    ]
