"""Tests for the Paperless-ngx client."""

from datetime import UTC, datetime

import aiohttp
from aiopaperless import (
    API_VERSION,
    PaperlessAuthenticationError,
    PaperlessClient,
    PaperlessConnectionError,
    PaperlessError,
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


@pytest.mark.parametrize(
    "url",
    [
        "paperless.example.com",
        "paperless.example.com:8000",
        "192.168.1.2:8000",
        "ftp://paperless.example.com",
        "https://",
        "http://[::1",
        "http://paperless.example.com:99999",
    ],
)
def test_invalid_url(url: str) -> None:
    """URLs that are not absolute http or https URLs are rejected."""
    with pytest.raises(ValueError, match="URL"):
        PaperlessClient(url, TOKEN)


def test_repr_hides_token() -> None:
    """The token never appears in the representation."""
    text = repr(PaperlessClient(SERVER_URL, TOKEN))
    assert TOKEN not in text
    assert "paperless.example.com" in text


# ALLOWED_VERSIONS of Paperless-ngx 2.x (up to 2.20) and 3.x, and of a
# possible future release that drops version 9.
SERVER_VERSIONS = pytest.mark.parametrize(
    ("allowed_versions", "expected"),
    [
        ([str(version) for version in range(1, 10)], 9),
        (["9", "10"], 10),
        (["10", "11"], 10),
    ],
    ids=["paperless_2", "paperless_3", "newer"],
)


@SERVER_VERSIONS
async def test_initialize(
    client: PaperlessClient,
    paperless: MockPaperless,
    allowed_versions: list[str],
    expected: int,
) -> None:
    """initialize() picks the newest API version both sides support."""
    paperless.allowed_versions = allowed_versions

    await client.initialize()

    assert client.api_version == expected
    assert client.server_version == "2.20.1"
    [request] = paperless.requests
    assert request.path == "/api/"
    assert request.headers["Accept"] == "application/json"


@SERVER_VERSIONS
async def test_requests_use_negotiated_version(
    client: PaperlessClient,
    paperless: MockPaperless,
    allowed_versions: list[str],
    expected: int,
) -> None:
    """Endpoint methods initialize the client and send the negotiated version."""
    paperless.allowed_versions = allowed_versions
    paperless.reply("/api/statistics/", load_fixture("statistics.json"))

    await client.statistics()

    [request] = paperless.endpoint_requests()
    assert request.headers["Accept"] == f"application/json; version={expected}"


async def test_initialize_once(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """The API version is negotiated only once."""
    paperless.reply("/api/documents/next_asn/", 5)

    await client.initialize()
    await client.next_asn()
    await client.next_asn()

    assert [request.path for request in paperless.requests] == [
        "/api/",
        "/api/documents/next_asn/",
        "/api/documents/next_asn/",
    ]


async def test_request_headers(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """Every request sends the token and the API version."""
    paperless.reply("/api/documents/next_asn/", 5)

    await client.next_asn()

    [request] = paperless.endpoint_requests()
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
    paperless.version_headers = headers

    with pytest.raises(PaperlessUnsupportedVersionError):
        await client.initialize()
    assert client.api_version is None


async def test_initialize_invalid_token(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """initialize() reports a rejected token."""
    paperless.reply("/api/", status=401, body='{"detail": "Invalid token."}')

    with pytest.raises(PaperlessInvalidTokenError):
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


async def test_statistics_without_documents(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """Paperless-ngx 2.x reports no character count without visible documents."""
    data = load_fixture("statistics.json")
    data |= {"documents_total": 0, "character_count": None}
    paperless.reply("/api/statistics/", data)

    statistics = await client.statistics()

    assert statistics.documents_total == 0
    assert statistics.character_count is None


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


async def test_null_strings_stay_none(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """Null values of text fields are not turned into the text "None"."""
    paperless.reply("/api/remote_version/", {"version": None})
    data = load_fixture("status.json")
    data["pngx_version"] = None
    paperless.reply("/api/status/", data)

    assert (await client.remote_version()).version is None
    assert (await client.status()).pngx_version is None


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
    paperless.reply("/api/statistics/", {"document_file_type_counts": [{}]})

    with pytest.raises(PaperlessResponseError, match="Statistics"):
        await client.statistics()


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
    error: type[PaperlessError],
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


async def test_invalid_utf8(client: PaperlessClient, paperless: MockPaperless) -> None:
    """A body that is not valid UTF-8 is an unexpected response."""
    paperless.reply("/api/statistics/", body=b'{"documents_total": "\xff"}')

    with pytest.raises(PaperlessResponseError, match="not valid JSON"):
        await client.statistics()


async def test_invalid_utf8_error_body(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """An error body that is not valid UTF-8 still gives an error with detail."""
    paperless.reply("/api/statistics/", status=500, body=b"proxy error \xff")

    with pytest.raises(PaperlessResponseError) as exc_info:
        await client.statistics()

    assert exc_info.value.detail == "proxy error \ufffd"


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
