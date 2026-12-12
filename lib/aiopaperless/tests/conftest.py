"""Fixtures for the aiopaperless tests.

The tests run the client against a local aiohttp server, so real HTTP
requests and responses are exercised.
"""

import asyncio
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer
from aiopaperless import PaperlessClient
import pytest

TOKEN = "s3cr3t-token"
FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> dict[str, Any]:
    """Load a JSON fixture with a Paperless-ngx response."""
    data: dict[str, Any] = json.loads((FIXTURES / name).read_text())
    return data


@dataclass
class Reply:
    """A canned response of the mock server."""

    status: int = 200
    body: str | bytes = ""
    headers: dict[str, str] = field(default_factory=dict)
    delay: float = 0


def accept_version(request: web.Request) -> str | None:
    """Return the API version requested in the Accept header, if any."""
    for param in request.headers.get("Accept", "").split(";")[1:]:
        name, _, value = param.partition("=")
        if name.strip() == "version":
            return value.strip()
    return None


@dataclass
class MockPaperless:
    """Local HTTP server that answers with canned responses.

    Like Paperless-ngx, it rejects API versions it does not allow with 406,
    answers /api/ with an API root and adds the version headers to responses
    for requests with the right token.
    """

    url: str
    replies: dict[str, Reply] = field(default_factory=dict)
    requests: list[web.Request] = field(default_factory=list)
    # ALLOWED_VERSIONS of the server; Paperless-ngx 3.x allows 9 and 10.
    allowed_versions: list[str] = field(default_factory=lambda: ["9", "10"])
    server_version: str = "2.20.1"
    # Replaces the version headers the server sends, if set.
    version_headers: dict[str, str] | None = None

    def reply(
        self,
        path: str,
        payload: Any = None,
        *,
        status: int = 200,
        body: str | bytes | None = None,
        headers: dict[str, str] | None = None,
        delay: float = 0,
    ) -> None:
        """Answer requests to path with the given response."""
        self.replies[path] = Reply(
            status=status,
            body=json.dumps(payload) if body is None else body,
            headers=headers or {},
            delay=delay,
        )

    def _version_headers(self, request: web.Request) -> dict[str, str]:
        """Return the version headers Paperless-ngx adds for a request."""
        if self.version_headers is not None:
            return self.version_headers
        if request.headers.get("Authorization") != f"Token {TOKEN}":
            return {}
        return {
            "X-Api-Version": self.allowed_versions[-1],
            "X-Version": self.server_version,
        }

    async def handle(self, request: web.Request) -> web.Response:
        """Return the canned response for the requested path."""
        self.requests.append(request)
        version = accept_version(request)
        if version is not None and version not in self.allowed_versions:
            return web.json_response(
                {"detail": "Invalid version in Accept header."}, status=406
            )
        reply = self.replies.get(request.path)
        if reply is None and request.path == "/api/":
            reply = Reply(body=json.dumps({"documents": f"{self.url}api/documents/"}))
        if reply is None:
            return web.Response(status=599, text=f"no reply for {request.path}")
        if reply.delay:
            await asyncio.sleep(reply.delay)
        return web.Response(
            status=reply.status,
            body=reply.body.encode() if isinstance(reply.body, str) else reply.body,
            content_type="application/json",
            headers={**self._version_headers(request), **reply.headers},
        )

    def endpoint_requests(self) -> list[web.Request]:
        """Return the requests apart from the API root used by initialize()."""
        return [request for request in self.requests if request.path != "/api/"]


@pytest.fixture
async def paperless() -> AsyncGenerator[MockPaperless]:
    """Start a mock Paperless-ngx server."""
    mock = MockPaperless(url="")
    app = web.Application()
    app.router.add_route("*", "/{tail:.*}", mock.handle)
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
