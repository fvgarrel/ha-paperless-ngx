"""Tests for the HTTP transport that later endpoints build on."""

import aiohttp
from aiopaperless import PaperlessTimeoutError
from aiopaperless._transport import Transport, encode_query
from conftest import TOKEN, MockPaperless, RecordedRequest, Reply
import pytest
from yarl import URL


@pytest.fixture
def transport(paperless: MockPaperless, session: aiohttp.ClientSession) -> Transport:
    """Return a transport for the API of the mock server."""
    return Transport(URL(paperless.url) / "api/", TOKEN, session=session, timeout=10)


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ({"page": 2, "page_size": 100}, {"page": "2", "page_size": "100"}),
        (
            {"is_inbox_tag": True, "deleted": False},
            {"is_inbox_tag": "true", "deleted": "false"},
        ),
        ({"tags__id__all": [1, 2, 3]}, {"tags__id__all": "1,2,3"}),
        (
            {"title__icontains": "Strom Januar", "owner": None},
            {"title__icontains": "Strom Januar"},
        ),
        ({"score": 0.5}, {"score": "0.5"}),
    ],
)
def test_encode_query(query: dict[str, object], expected: dict[str, str]) -> None:
    """Query values are encoded the way Paperless-ngx filters expect them."""
    assert encode_query(query) == expected  # type: ignore[arg-type]


async def test_query(transport: Transport, paperless: MockPaperless) -> None:
    """Query parameters are sent with the request."""
    paperless.reply("/api/tags/", {"count": 0, "results": []})

    await transport.get_json("tags/", query={"is_inbox_tag": True, "id__in": [4, 5]})

    [request] = paperless.requests
    assert request.query == {"is_inbox_tag": "true", "id__in": "4,5"}


async def test_json_body(transport: Transport, paperless: MockPaperless) -> None:
    """A JSON body is sent with the method of the request."""

    def created(request: RecordedRequest) -> Reply:
        return Reply(status=201, body=request.body)

    paperless.handle("/api/tags/", created, method="POST")

    response = await transport.request("POST", "tags/", json_body={"name": "Rechnung"})

    assert response.status == 201
    assert response.json() == {"name": "Rechnung"}
    [request] = paperless.requests
    assert request.method == "POST"
    assert request.headers["Content-Type"] == "application/json"


async def test_form_data(transport: Transport, paperless: MockPaperless) -> None:
    """Form data, as used for uploads, is sent as multipart body."""
    paperless.reply("/api/documents/post_document/", "a-task-id", method="POST")
    form = aiohttp.FormData()
    form.add_field("document", b"%PDF-1.7", filename="scan.pdf")
    form.add_field("tags", "1")
    form.add_field("tags", "2")

    response = await transport.request("POST", "documents/post_document/", data=form)

    assert response.json() == "a-task-id"
    [request] = paperless.requests
    assert request.headers["Content-Type"].startswith("multipart/form-data")
    assert b'filename="scan.pdf"' in request.body


async def test_empty_response(transport: Transport, paperless: MockPaperless) -> None:
    """A response without body, as for DELETE, has no JSON."""
    paperless.reply("/api/tags/4/", method="DELETE", status=204)

    response = await transport.request("DELETE", "tags/4/")

    assert response.status == 204
    assert response.body == b""
    assert response.json() is None


async def test_binary_response(transport: Transport, paperless: MockPaperless) -> None:
    """Responses that are not JSON, such as downloads, are available as bytes."""
    paperless.reply(
        "/api/documents/1/download/", body=b"%PDF-1.7", content_type="application/pdf"
    )

    response = await transport.request("GET", "documents/1/download/")

    assert response.body == b"%PDF-1.7"
    assert response.headers["Content-Type"] == "application/pdf"


async def test_timeout_per_request(
    transport: Transport, paperless: MockPaperless
) -> None:
    """A request can use its own timeout instead of the default."""
    paperless.reply("/api/statistics/", {}, delay=1)

    with pytest.raises(PaperlessTimeoutError, match="0.05 s"):
        await transport.request("GET", "statistics/", timeout=0.05)


async def test_queued_replies(transport: Transport, paperless: MockPaperless) -> None:
    """The mock server returns queued replies in order and repeats the last."""
    paperless.reply("/api/tags/", {"page": 1})
    paperless.then("/api/tags/", {"page": 2})

    pages = [(await transport.get_json("tags/"))["page"] for _ in range(3)]

    assert pages == [1, 2, 2]
