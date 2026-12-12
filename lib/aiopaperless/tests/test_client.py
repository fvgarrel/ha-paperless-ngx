"""Tests for the Paperless-ngx client."""

from datetime import UTC, datetime

import aiohttp
from aiopaperless import (
    API_VERSION,
    PaperlessAuthenticationError,
    PaperlessClient,
    PaperlessConnectionError,
    PaperlessForbiddenError,
    PaperlessInactiveUserError,
    PaperlessInvalidTokenError,
    PaperlessNotFoundError,
    PaperlessResponseError,
    PaperlessTimeoutError,
    PaperlessUnsupportedVersionError,
    RemoteVersion,
    ServiceStatus,
    Statistics,
    Status,
)
from conftest import TOKEN, MockPaperless, load_fixture
import pytest
from yarl import URL

SERVER_URL = "https://paperless.example.com"


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://paperless.example.com", "https://paperless.example.com/api/"),
        ("https://paperless.example.com/", "https://paperless.example.com/api/"),
        ("https://paperless.example.com/api", "https://paperless.example.com/api/"),
        ("https://paperless.example.com/api/", "https://paperless.example.com/api/"),
        ("http://192.168.1.2:8000/paperless", "http://192.168.1.2:8000/paperless/api/"),
        ("https://paperless.example.com/?a=1#x", "https://paperless.example.com/api/"),
    ],
)
def test_base_url(url: str, expected: str) -> None:
    """The API base URL is derived from any form of the server URL."""
    assert PaperlessClient(url, TOKEN).base_url == URL(expected)


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://paperless.example.com/api/", "https://paperless.example.com/"),
        ("http://192.168.1.2:8000/paperless", "http://192.168.1.2:8000/paperless/"),
    ],
)
def test_server_url(url: str, expected: str) -> None:
    """The web interface URL is the API URL without /api/."""
    assert PaperlessClient(url, TOKEN).server_url == URL(expected)


def test_repr_hides_token() -> None:
    """The token never appears in the representation."""
    text = repr(PaperlessClient(SERVER_URL, TOKEN))
    assert TOKEN not in text
    assert "paperless.example.com" in text


async def test_initialize(client: PaperlessClient, paperless: MockPaperless) -> None:
    """initialize() stores the API and server version."""
    paperless.reply("/api/", {}, headers={"X-Api-Version": "10", "X-Version": "2.20.1"})

    await client.initialize()

    assert client.api_version == 10
    assert client.server_version == "2.20.1"


async def test_request_headers(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """Every request sends the token and the API version."""
    paperless.reply("/api/documents/next_asn/", 5)

    await client.next_asn()

    request = paperless.requests[0]
    assert request.method == "GET"
    assert request.path == "/api/documents/next_asn/"
    assert request.headers["Accept"] == f"application/json; version={API_VERSION}"
    assert request.headers["Authorization"] == f"Token {TOKEN}"


@pytest.mark.parametrize(
    "headers",
    [{}, {"X-Api-Version": "ten"}, {"X-Api-Version": "8"}],
    ids=["missing", "invalid", "too_old"],
)
async def test_initialize_unsupported_version(
    client: PaperlessClient, paperless: MockPaperless, headers: dict[str, str]
) -> None:
    """Servers without a usable API version are rejected."""
    paperless.reply("/api/", {}, headers=headers)

    with pytest.raises(PaperlessUnsupportedVersionError):
        await client.initialize()
    assert client.api_version is None


async def test_statistics(client: PaperlessClient, paperless: MockPaperless) -> None:
    """Statistics are parsed into a model."""
    paperless.reply("/api/statistics/", load_fixture("statistics.json"))

    statistics = await client.statistics()

    assert isinstance(statistics, Statistics)
    assert statistics.documents_total == 999
    assert statistics.documents_inbox == 9
    assert statistics.document_file_type_counts[0].mime_type == "application/pdf"
    assert statistics.current_asn == 99


async def test_statistics_without_inbox(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """A server without inbox tags reports no inbox count."""
    paperless.reply(
        "/api/statistics/",
        {"documents_total": 3, "documents_inbox": None, "inbox_tags": None},
    )

    statistics = await client.statistics()

    assert statistics.documents_total == 3
    assert statistics.documents_inbox is None
    assert statistics.tag_count == 0


async def test_status(client: PaperlessClient, paperless: MockPaperless) -> None:
    """The system status is parsed, including enums and timestamps."""
    paperless.reply("/api/status/", load_fixture("status.json"))

    status = await client.status()

    assert isinstance(status, Status)
    assert status.pngx_version == "2.3.0"
    assert status.storage is not None
    assert status.storage.total == 62101651456
    assert status.database is not None
    assert status.database.status is ServiceStatus.OK
    assert status.tasks is not None
    assert status.tasks.classifier_last_trained == datetime(
        2025, 5, 25, 15, 5, 15, 824671, tzinfo=UTC
    )


async def test_status_tolerates_new_and_unknown_values(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """Unknown status values and fields from newer servers do not break parsing."""
    data = load_fixture("status.json")
    data["tasks"]["redis_status"] = "DEGRADED"
    data["tasks"]["llmindex_status"] = "OK"
    data["websocket_connected"] = "OK"
    paperless.reply("/api/status/", data)

    status = await client.status()

    assert status.tasks is not None
    assert status.tasks.redis_status is ServiceStatus.UNKNOWN


async def test_remote_version(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """The remote version is parsed into a model."""
    paperless.reply("/api/remote_version/", load_fixture("remote_version.json"))

    assert await client.remote_version() == RemoteVersion(
        version="v2.3.0", update_available=True
    )


async def test_next_asn(client: PaperlessClient, paperless: MockPaperless) -> None:
    """The next ASN is returned as an integer."""
    paperless.reply("/api/documents/next_asn/", 101)

    assert await client.next_asn() == 101


@pytest.mark.parametrize("payload", ["101", True, None])
async def test_next_asn_invalid(
    client: PaperlessClient, paperless: MockPaperless, payload: object
) -> None:
    """Anything but an integer is an unexpected response."""
    paperless.reply("/api/documents/next_asn/", payload)

    with pytest.raises(PaperlessResponseError):
        await client.next_asn()


async def test_object_expected(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """Endpoints that return objects reject other JSON values."""
    paperless.reply("/api/statistics/", [1, 2])

    with pytest.raises(PaperlessResponseError, match="Expected a JSON object"):
        await client.statistics()


async def test_missing_field(client: PaperlessClient, paperless: MockPaperless) -> None:
    """A response without a required field is an unexpected response."""
    paperless.reply("/api/status/", {"storage": {}})

    with pytest.raises(PaperlessResponseError, match="Status"):
        await client.status()


async def test_invalid_field_value(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """A field of the wrong type is an unexpected response."""
    paperless.reply("/api/statistics/", {"documents_total": "many"})

    with pytest.raises(PaperlessResponseError, match="Statistics"):
        await client.statistics()


@pytest.mark.parametrize(
    ("status", "body", "error"),
    [
        (401, '{"detail": "Invalid token."}', PaperlessInvalidTokenError),
        (403, '{"detail": "Invalid token."}', PaperlessInvalidTokenError),
        (401, '{"detail": "User inactive or deleted."}', PaperlessInactiveUserError),
        (403, '{"detail": "User inactive or deleted."}', PaperlessInactiveUserError),
        (401, '{"detail": "Something else."}', PaperlessAuthenticationError),
        (403, "Insufficient permissions", PaperlessForbiddenError),
        (403, '{"detail": "You do not have permission."}', PaperlessForbiddenError),
        (404, '{"detail": "Not found."}', PaperlessNotFoundError),
        (
            406,
            '{"detail": "Invalid version in Accept header."}',
            PaperlessUnsupportedVersionError,
        ),
        (500, "", PaperlessResponseError),
        (502, "[1]", PaperlessResponseError),
        (500, '{"detail": 42}', PaperlessResponseError),
    ],
)
async def test_http_errors(
    client: PaperlessClient,
    paperless: MockPaperless,
    status: int,
    body: str,
    error: type[Exception],
) -> None:
    """HTTP errors are translated into specific exceptions."""
    paperless.reply("/api/statistics/", status=status, body=body)

    with pytest.raises(error) as exc_info:
        await client.statistics()

    assert type(exc_info.value) is error
    assert exc_info.value.status == status


async def test_error_detail(client: PaperlessClient, paperless: MockPaperless) -> None:
    """The server's detail text is kept on the exception."""
    paperless.reply("/api/status/", status=403, body="Insufficient permissions\n")

    with pytest.raises(PaperlessForbiddenError) as exc_info:
        await client.status()

    assert exc_info.value.detail == "Insufficient permissions"


async def test_redirect(client: PaperlessClient, paperless: MockPaperless) -> None:
    """A redirect, e.g. to a login page, is not followed."""
    paperless.reply(
        "/api/statistics/", status=302, headers={"Location": "/accounts/login/"}
    )

    with pytest.raises(PaperlessResponseError, match="redirect"):
        await client.statistics()


async def test_invalid_json(client: PaperlessClient, paperless: MockPaperless) -> None:
    """A body that is not JSON is an unexpected response."""
    paperless.reply("/api/statistics/", body="<html>proxy page</html>")

    with pytest.raises(PaperlessResponseError, match="not valid JSON"):
        await client.statistics()


async def test_empty_body(client: PaperlessClient, paperless: MockPaperless) -> None:
    """An empty body is not an object."""
    paperless.reply("/api/statistics/", body="")

    with pytest.raises(PaperlessResponseError):
        await client.statistics()


async def test_connection_error(session: aiohttp.ClientSession) -> None:
    """Network errors become connection errors."""
    client = PaperlessClient("http://127.0.0.1:9", TOKEN, session=session)

    with pytest.raises(PaperlessConnectionError):
        await client.statistics()


async def test_timeout(
    session: aiohttp.ClientSession, paperless: MockPaperless
) -> None:
    """A slow server raises a timeout error."""
    paperless.reply("/api/statistics/", {}, delay=1)
    client = PaperlessClient(paperless.url, TOKEN, session=session, timeout=0.05)

    with pytest.raises(PaperlessTimeoutError):
        await client.statistics()


async def test_own_session_is_closed(paperless: MockPaperless) -> None:
    """A session created by the client is closed when the context ends."""
    paperless.reply("/api/documents/next_asn/", 1)

    async with PaperlessClient(paperless.url, TOKEN) as client:
        assert await client.next_asn() == 1
        session = client._session  # noqa: SLF001
        assert session is not None

    assert session.closed
    assert client._session is None  # noqa: SLF001


async def test_external_session_stays_open(
    session: aiohttp.ClientSession, paperless: MockPaperless
) -> None:
    """A session passed in by the caller is never closed by the client."""
    paperless.reply("/api/documents/next_asn/", 1)

    async with PaperlessClient(paperless.url, TOKEN, session=session) as client:
        await client.next_asn()

    assert not session.closed
