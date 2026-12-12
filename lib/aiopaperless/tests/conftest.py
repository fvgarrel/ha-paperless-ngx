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
    body: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    delay: float = 0


@dataclass
class MockPaperless:
    """Local HTTP server that answers with canned responses."""

    url: str
    replies: dict[str, Reply] = field(default_factory=dict)
    requests: list[web.Request] = field(default_factory=list)

    def reply(
        self,
        path: str,
        payload: Any = None,
        *,
        status: int = 200,
        body: str | None = None,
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

    async def handle(self, request: web.Request) -> web.Response:
        """Return the canned response for the requested path."""
        self.requests.append(request)
        reply = self.replies.get(request.path)
        if reply is None:
            return web.Response(status=599, text=f"no reply for {request.path}")
        if reply.delay:
            await asyncio.sleep(reply.delay)
        return web.Response(status=reply.status, text=reply.body, headers=reply.headers)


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
