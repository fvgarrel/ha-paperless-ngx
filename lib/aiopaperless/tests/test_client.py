"""Tests for the Paperless-ngx client."""

from datetime import UTC, datetime
from typing import Any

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
    PaperlessValidationError,
    Profile,
    RemoteVersion,
    ServiceStatus,
    Statistics,
    SystemStatus,
    UiSettings,
)
from aiopaperless._transport import Response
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
    ("url", "expected"),
    [
        ("paperless.example.com", "https://paperless.example.com/api/"),
        (
            " paperless.example.com:8000/paperless ",
            "https://paperless.example.com:8000/paperless/api/",
        ),
        ("192.168.1.2:8000", "https://192.168.1.2:8000/api/"),
        ("fd00::2", "https://[fd00::2]/api/"),
        ("[fd00::2]:8000", "https://[fd00::2]:8000/api/"),
        (URL("paperless.example.com:8000"), "https://paperless.example.com:8000/api/"),
        (" https://paperless.example.com ", "https://paperless.example.com/api/"),
        ("HTTP://paperless.example.com", "http://paperless.example.com/api/"),
    ],
)
def test_base_url_host(url: str | URL, expected: str) -> None:
    """A host without a scheme starts with https."""
    assert PaperlessClient(url, TOKEN).base_url == URL(expected)


@pytest.mark.parametrize(
    "url",
    [
        "",
        "paperless.example.com:99999",
        "[::1",
        "ftp://paperless.example.com",
        "https://",
        "http://[::1",
        "http://paperless.example.com:99999",
    ],
)
def test_invalid_url(url: str) -> None:
    """Anything but an http or https URL or a host is rejected."""
    with pytest.raises(ValueError, match="URL"):
        PaperlessClient(url, TOKEN)


def test_repr_hides_token() -> None:
    """The token never appears in the representation."""
    text = repr(PaperlessClient(SERVER_URL, TOKEN))
    assert TOKEN not in text
    assert "paperless.example.com" in text


async def test_initialize(client: PaperlessClient, paperless: MockPaperless) -> None:
    """initialize() checks the API version and stores the server version."""
    await client.initialize()

    assert client.api_version == 10
    assert client.server_version == "3.6.0"
    assert client.profile == Profile(email="", first_name="", last_name="")
    [request] = paperless.requests
    assert request.path == "/api/profile/"
    assert request.headers["Accept"] == f"application/json; version={API_VERSION}"


async def test_initialize_profile(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """initialize() keeps the profile of the user, but not the token in it."""
    paperless.reply("/api/profile/", load_fixture("profile.json"))

    await client.initialize()

    assert client.profile == Profile(
        email="jane@example.com", first_name="Jane", last_name="Doe"
    )
    assert TOKEN not in repr(client.profile)


async def test_initialize_invalid_profile(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """A profile response that does not parse is an unexpected response."""
    paperless.reply("/api/profile/", {"email": None})

    with pytest.raises(PaperlessResponseError, match="Profile"):
        await client.initialize()
    assert client.api_version is None
    assert client.profile is None


async def test_initialize_newer_server(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """A server that also supports newer API versions is accepted."""
    paperless.allowed_versions = ["10", "11"]

    await client.initialize()

    assert client.api_version == 11


async def test_initialize_paperless_2(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """Paperless-ngx 2.x rejects API version 10 and is not supported."""
    paperless.allowed_versions = [str(version) for version in range(1, 10)]

    with pytest.raises(PaperlessUnsupportedVersionError) as exc_info:
        await client.initialize()

    assert exc_info.value.status == 406
    assert client.api_version is None


async def test_request_headers(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """Every request sends the token and the API version."""
    paperless.reply("/api/documents/next_asn/", 5)

    await client.documents.next_asn()

    [request] = paperless.requests
    assert request.method == "GET"
    assert request.path == "/api/documents/next_asn/"
    assert request.headers["Accept"] == f"application/json; version={API_VERSION}"
    assert request.headers["Authorization"] == f"Token {TOKEN}"


@pytest.mark.parametrize(
    "headers",
    [{}, {"X-Api-Version": "ten"}, {"X-Api-Version": "9"}],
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
    paperless.reply("/api/profile/", status=401, body='{"detail": "Invalid token."}')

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
    data = load_fixture("statistics.json")
    data |= {"documents_inbox": None, "inbox_tag": None, "inbox_tags": None}
    paperless.reply("/api/statistics/", data)

    statistics = await client.statistics()

    assert statistics.documents_inbox is None
    assert statistics.inbox_tags is None


@pytest.mark.parametrize(
    ("method", "fixture", "model"),
    [
        ("statistics", "paperless_3_6_statistics.json", Statistics),
        ("system_status", "paperless_3_6_status.json", SystemStatus),
        ("remote_version", "paperless_3_6_remote_version.json", RemoteVersion),
    ],
)
async def test_real_responses(
    client: PaperlessClient,
    paperless: MockPaperless,
    method: str,
    fixture: str,
    model: type,
) -> None:
    """Responses captured from Paperless-ngx 3.6.0 parse into the models."""
    path = {"system_status": "status"}.get(method, method)
    paperless.reply(f"/api/{path}/", load_fixture(fixture))

    assert isinstance(await getattr(client, method)(), model)


async def test_status(client: PaperlessClient, paperless: MockPaperless) -> None:
    """The system status is parsed, including enums and timestamps."""
    paperless.reply("/api/status/", load_fixture("status.json"))

    status = await client.system_status()

    assert isinstance(status, SystemStatus)
    assert status.pngx_version == "2.3.0"
    assert status.storage.total == 62101651456
    assert status.database.status is ServiceStatus.OK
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

    status = await client.system_status()

    assert status.tasks.redis_status is ServiceStatus.UNKNOWN


async def test_remote_version(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """The remote version is parsed into a model."""
    paperless.reply("/api/remote_version/", load_fixture("remote_version.json"))

    assert await client.remote_version() == RemoteVersion(
        version="v2.3.0", update_available=True
    )


async def test_ui_settings(client: PaperlessClient, paperless: MockPaperless) -> None:
    """The UI settings are parsed, including the user and its permissions."""
    paperless.reply("/api/ui_settings/", load_fixture("ui_settings.json"))

    ui_settings = await client.ui_settings()

    assert isinstance(ui_settings, UiSettings)
    assert ui_settings.user.id == 3
    assert ui_settings.user.username == "jane"
    assert ui_settings.user.first_name == "Jane"
    assert ui_settings.user.groups == [1]
    assert ui_settings.settings["language"] == "de-de"
    assert "view_uisettings" in ui_settings.permissions
    [request] = paperless.requests
    assert request.path == "/api/ui_settings/"


async def test_ui_settings_without_names(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """The server leaves out empty first and last names."""
    data = load_fixture("ui_settings.json")
    del data["user"]["first_name"]
    del data["user"]["last_name"]
    paperless.reply("/api/ui_settings/", data)

    user = (await client.ui_settings()).user

    assert user.first_name == ""
    assert user.last_name == ""


async def test_ui_settings_forbidden(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """Without the permission to view UI settings the request is forbidden."""
    paperless.reply(
        "/api/ui_settings/",
        status=403,
        body='{"detail": "You do not have permission to perform this action."}',
    )

    with pytest.raises(PaperlessForbiddenError):
        await client.ui_settings()


@pytest.mark.parametrize("version", [None, 3])
async def test_text_fields_are_strict(
    client: PaperlessClient, paperless: MockPaperless, version: object
) -> None:
    """Text fields reject other values instead of turning them into text."""
    paperless.reply(
        "/api/remote_version/", {"version": version, "update_available": False}
    )

    with pytest.raises(PaperlessResponseError, match="RemoteVersion"):
        await client.remote_version()


async def test_missing_required_field(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """A field API version 10 always sends must be present."""
    data = load_fixture("statistics.json")
    del data["documents_total"]
    paperless.reply("/api/statistics/", data)

    with pytest.raises(PaperlessResponseError, match="documents_total"):
        await client.statistics()


async def test_next_asn(client: PaperlessClient, paperless: MockPaperless) -> None:
    """The next ASN is returned as an integer."""
    paperless.reply("/api/documents/next_asn/", 101)

    assert await client.documents.next_asn() == 101


@pytest.mark.parametrize("payload", ["101", True, None])
async def test_next_asn_invalid(
    client: PaperlessClient, paperless: MockPaperless, payload: object
) -> None:
    """Anything but an integer is an unexpected response."""
    paperless.reply("/api/documents/next_asn/", payload)

    with pytest.raises(PaperlessResponseError):
        await client.documents.next_asn()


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
        (
            400,
            '{"name": ["This field is required."]}',
            PaperlessValidationError,
        ),
        (400, "Bad Request", PaperlessResponseError),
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


async def test_validation_errors(
    client: PaperlessClient, paperless: MockPaperless
) -> None:
    """The errors by field of a rejected request are kept on the exception."""
    paperless.reply(
        "/api/statistics/",
        status=400,
        body='{"name": ["This field is required."], "detail": "Invalid input."}',
    )

    with pytest.raises(PaperlessValidationError) as exc_info:
        await client.statistics()

    assert exc_info.value.errors["name"] == ["This field is required."]
    assert exc_info.value.detail == "Invalid input."


async def test_error_detail(client: PaperlessClient, paperless: MockPaperless) -> None:
    """The server's detail text is kept on the exception."""
    paperless.reply("/api/status/", status=403, body="Insufficient permissions\n")

    with pytest.raises(PaperlessForbiddenError) as exc_info:
        await client.system_status()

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


def _record_base_urls(
    client: PaperlessClient, monkeypatch: pytest.MonkeyPatch
) -> list[URL]:
    """Return a list that gets the base URL of every request of the client."""
    transport = client._transport  # noqa: SLF001
    request = transport.request
    base_urls: list[URL] = []

    async def record(method: str, path: str, **kwargs: Any) -> Response:
        base_urls.append(transport.base_url)
        return await request(method, path, **kwargs)

    monkeypatch.setattr(transport, "request", record)
    return base_urls


async def test_initialize_host_http_fallback(
    paperless: MockPaperless,
    session: aiohttp.ClientSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A host is tried with http if https cannot reach the server.

    The mock server speaks plain HTTP, so the TLS handshake of https fails.
    """
    server_url = URL(paperless.url)
    client = PaperlessClient(server_url.host_port_subcomponent, TOKEN, session=session)
    base_urls = _record_base_urls(client, monkeypatch)

    await client.initialize()

    assert client.server_url == server_url
    assert client.base_url == server_url / "api/"
    assert base_urls == [server_url.with_scheme("https") / "api/", client.base_url]
    assert client.profile is not None
    [request] = paperless.requests
    assert request.path == "/api/profile/"

    # Once a URL worked, the client keeps it.
    await client.initialize()

    assert base_urls[2:] == [client.base_url]


@pytest.mark.parametrize(
    "error",
    [
        PaperlessInvalidTokenError(status=401),
        PaperlessResponseError(status=302),
        PaperlessUnsupportedVersionError(),
    ],
)
async def test_initialize_host_no_fallback_when_server_answers(
    session: aiohttp.ClientSession,
    monkeypatch: pytest.MonkeyPatch,
    error: PaperlessError,
) -> None:
    """No http request follows if the server answers with https, even with an error."""
    client = PaperlessClient("paperless.example.com", TOKEN, session=session)
    base_urls: list[URL] = []

    async def answer(method: str, path: str, **kwargs: Any) -> Response:
        base_urls.append(client.base_url)
        raise error

    monkeypatch.setattr(client._transport, "request", answer)  # noqa: SLF001

    with pytest.raises(type(error)):
        await client.initialize()

    assert base_urls == [URL("https://paperless.example.com/api/")]


async def test_initialize_host_unreachable(
    session: aiohttp.ClientSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The error of http is raised if neither https nor http works."""
    client = PaperlessClient("127.0.0.1:9", TOKEN, session=session)
    base_urls = _record_base_urls(client, monkeypatch)

    with pytest.raises(PaperlessConnectionError, match="http://127.0.0.1:9/"):
        await client.initialize()

    assert base_urls == [
        URL("https://127.0.0.1:9/api/"),
        URL("http://127.0.0.1:9/api/"),
    ]

    # Without a URL that worked, the next call tries https again.
    with pytest.raises(PaperlessConnectionError):
        await client.initialize()

    assert base_urls[2] == URL("https://127.0.0.1:9/api/")


async def test_initialize_url_no_fallback(
    session: aiohttp.ClientSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A URL with a scheme is not tried with another scheme."""
    client = PaperlessClient("https://127.0.0.1:9", TOKEN, session=session)
    base_urls = _record_base_urls(client, monkeypatch)

    with pytest.raises(PaperlessConnectionError):
        await client.initialize()

    assert base_urls == [URL("https://127.0.0.1:9/api/")]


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
        assert await client.documents.next_asn() == 1
        session = client._transport._session  # noqa: SLF001
        assert session is not None

    assert session.closed
    assert client._transport._session is None  # noqa: SLF001


async def test_external_session_stays_open(
    session: aiohttp.ClientSession, paperless: MockPaperless
) -> None:
    """A session passed in by the caller is never closed by the client."""
    paperless.reply("/api/documents/next_asn/", 1)

    async with PaperlessClient(paperless.url, TOKEN, session=session) as client:
        await client.documents.next_asn()

    assert not session.closed
