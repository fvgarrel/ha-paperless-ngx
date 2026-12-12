"""Fixtures for the aiopaperless tests.

The tests run the client against a local aiohttp server, so real HTTP
requests and responses are exercised.
"""

import asyncio
from collections.abc import AsyncGenerator, Callable, Mapping
from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer
from aiopaperless import PaperlessClient
from multidict import CIMultiDict
import pytest

TOKEN = "s3cr3t-token"
FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> dict[str, Any]:
    """Load a JSON fixture with a Paperless-ngx response."""
    data: dict[str, Any] = json.loads((FIXTURES / name).read_text())
    return data


@dataclass(frozen=True, kw_only=True)
class RecordedRequest:
    """A request the mock server received."""

    method: str
    path: str
    query: Mapping[str, str]
    headers: CIMultiDict[str]
    body: bytes

    def json(self) -> Any:
        """Return the decoded JSON body."""
        return json.loads(self.body)


@dataclass(frozen=True, kw_only=True)
class Reply:
    """A canned response of the mock server."""

    status: int = 200
    body: bytes = b""
    content_type: str = "application/json"
    headers: Mapping[str, str] = field(default_factory=dict)
    delay: float = 0


type Handler = Callable[[RecordedRequest], Reply]


def accept_version(headers: CIMultiDict[str]) -> str | None:
    """Return the API version requested in the Accept header, if any."""
    for param in headers.get("Accept", "").split(";")[1:]:
        name, _, value = param.partition("=")
        if name.strip() == "version":
            return value.strip()
    return None


@dataclass
class MockPaperless:
    """Local HTTP server that answers like Paperless-ngx.

    Routes are matched by method and path. Replies registered for a route are
    returned in order and the last one is repeated, so paginated or changing
    responses can be tested; a handler can build replies from the request.

    Like Paperless-ngx, the server rejects API versions it does not allow with
    406, redirects the API root to the API documentation, answers the profile
    endpoint and adds the version headers for requests with the right token.
    """

    url: str = ""
    routes: dict[tuple[str, str], list[Reply] | Handler] = field(default_factory=dict)
    requests: list[RecordedRequest] = field(default_factory=list)
    # ALLOWED_VERSIONS of the server; Paperless-ngx 3.x allows 9 and 10.
    allowed_versions: list[str] = field(default_factory=lambda: ["9", "10"])
    server_version: str = "3.6.0"
    # Replaces the version headers the server sends, if set.
    version_headers: dict[str, str] | None = None

    def __post_init__(self) -> None:
        """Add the routes every Paperless-ngx server has."""
        self.reply("/api/", status=302, headers={"Location": "schema/view/"})
        self.reply("/api/profile/", {"email": "", "first_name": "", "last_name": ""})

    def reply(
        self,
        path: str,
        payload: Any = None,
        *,
        method: str = "GET",
        status: int = 200,
        body: str | bytes | None = None,
        content_type: str = "application/json",
        headers: Mapping[str, str] | None = None,
        delay: float = 0,
    ) -> None:
        """Answer requests to a route with the given response.

        The payload is sent as JSON unless a raw body is given. Calling this
        again for the same route replaces earlier replies.
        """
        if body is None:
            body = b"" if payload is None and status != 200 else json.dumps(payload)
        self.routes[method, path] = [
            Reply(
                status=status,
                body=body.encode() if isinstance(body, str) else body,
                content_type=content_type,
                headers=headers or {},
                delay=delay,
            )
        ]

    def then(self, path: str, payload: Any, *, method: str = "GET") -> None:
        """Queue another JSON reply for a route after the earlier ones."""
        replies = self.routes[method, path]
        assert isinstance(replies, list)
        replies.append(Reply(body=json.dumps(payload).encode()))

    def handle(self, path: str, handler: Handler, *, method: str = "GET") -> None:
        """Answer requests to a route with replies built by a handler."""
        self.routes[method, path] = handler

    def _version_headers(self, request: RecordedRequest) -> Mapping[str, str]:
        """Return the version headers Paperless-ngx adds for a request."""
        if self.version_headers is not None:
            return self.version_headers
        if request.headers.get("Authorization") != f"Token {TOKEN}":
            return {}
        return {
            "X-Api-Version": self.allowed_versions[-1],
            "X-Version": self.server_version,
        }

    def _reply_for(self, request: RecordedRequest) -> Reply:
        """Return the reply for a request."""
        version = accept_version(request.headers)
        if version is not None and version not in self.allowed_versions:
            return Reply(
                status=406,
                body=b'{"detail": "Invalid version in \\"Accept\\" header."}',
            )
        route = self.routes.get((request.method, request.path))
        if route is None:
            return Reply(status=599, body=f"no reply for {request.path}".encode())
        if callable(route):
            return route(request)
        return route.pop(0) if len(route) > 1 else route[0]

    async def dispatch(self, request: web.Request) -> web.Response:
        """Record a request and answer it."""
        recorded = RecordedRequest(
            method=request.method,
            path=request.path,
            query=dict(request.query),
            headers=CIMultiDict(request.headers),
            body=await request.read(),
        )
        self.requests.append(recorded)
        reply = self._reply_for(recorded)
        if reply.delay:
            await asyncio.sleep(reply.delay)
        return web.Response(
            status=reply.status,
            body=reply.body,
            content_type=reply.content_type,
            headers={**self._version_headers(recorded), **reply.headers},
        )


@pytest.fixture
async def paperless() -> AsyncGenerator[MockPaperless]:
    """Start a mock Paperless-ngx server."""
    mock = MockPaperless()
    app = web.Application()
    app.router.add_route("*", "/{tail:.*}", mock.dispatch)
    server = TestServer(app)
    await server.start_server()
    mock.url = str(server.make_url("/"))
    yield mock
    await server.close()


@pytest.fixture
async def session() -> AsyncGenerator[aiohttp.ClientSession]:
    """Return an aiohttp session owned by the test."""
    async with aiohttp.ClientSession() as client_session:
        yield client_session


@pytest.fixture
def client(paperless: MockPaperless, session: aiohttp.ClientSession) -> PaperlessClient:
    """Return a client for the mock server that uses the test's session."""
    return PaperlessClient(paperless.url, TOKEN, session=session)
