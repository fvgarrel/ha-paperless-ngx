"""Client for the Paperless-ngx REST API."""

import asyncio
from collections.abc import Mapping
import json
import logging
import socket
from types import TracebackType
from typing import Any, Self, override

import aiohttp
from mashumaro import DataClassDictMixin
from mashumaro.exceptions import InvalidFieldValue, MissingField
from yarl import URL

from .const import (
    API_VERSION,
    DEFAULT_TIMEOUT,
    DETAIL_INACTIVE_USER,
    DETAIL_INVALID_TOKEN,
    HEADER_API_VERSION,
    HEADER_SERVER_VERSION,
    MIN_API_VERSION,
)
from .exceptions import (
    PaperlessAuthenticationError,
    PaperlessConnectionError,
    PaperlessForbiddenError,
    PaperlessInactiveUserError,
    PaperlessInvalidTokenError,
    PaperlessNotFoundError,
    PaperlessResponseError,
    PaperlessTimeoutError,
    PaperlessUnsupportedVersionError,
)
from .models import RemoteVersion, Statistics, Status

_LOGGER = logging.getLogger(__name__)


def _api_url(url: str | URL) -> URL:
    """Return the API base URL for a server URL, with or without /api.

    Raises ValueError if the URL is not an absolute http or https URL.
    """
    try:
        base = URL(url)
    except ValueError as err:
        msg = f"Invalid URL {str(url)!r}: {err}"
        raise ValueError(msg) from err
    if base.scheme not in ("http", "https") or not base.host:
        msg = f"Not an absolute http or https URL: {str(url)!r}"
        raise ValueError(msg)
    path = base.path.rstrip("/")
    if path.endswith("/api"):
        path = path.removesuffix("/api")
    return base.with_path(f"{path}/api/").with_query(None).with_fragment(None)


class PaperlessClient:
    """Asynchronous client for one Paperless-ngx server.

    Pass the aiohttp session of the application. Without one, the client
    creates its own session and closes it in close() or at the end of an
    ``async with`` block.

    The client negotiates the API version with the server in initialize().
    Endpoint methods call initialize() themselves if it has not run yet.
    """

    def __init__(
        self,
        url: str | URL,
        token: str,
        *,
        session: aiohttp.ClientSession | None = None,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        """Initialize the client."""
        self._base_url = _api_url(url)
        self._token = token
        self._session = session
        self._close_session = False
        self._timeout = timeout
        self._api_version: int | None = None
        self._server_version: str | None = None

    @override
    def __repr__(self) -> str:
        """Return a representation without the token."""
        return f"{type(self).__name__}(base_url={str(self._base_url)!r})"

    @property
    def server_url(self) -> URL:
        """Return the URL of the Paperless-ngx web interface."""
        return self._base_url.with_path(self._base_url.path.removesuffix("api/"))

    @property
    def base_url(self) -> URL:
        """Return the base URL of the API."""
        return self._base_url

    @property
    def api_version(self) -> int | None:
        """Return the API version used for requests, known after initialize()."""
        return self._api_version

    @property
    def server_version(self) -> str | None:
        """Return the Paperless-ngx version, known after initialize()."""
        return self._server_version

    async def initialize(self) -> None:
        """Check connection and credentials, and negotiate the API version.

        The request goes out without an API version, so every server accepts
        it. The server answers with the newest API version it supports; the
        client then uses the newest version both sides support.
        """
        _, headers = await self._request("GET", "", api_version=None)
        raw_version = headers.get(HEADER_API_VERSION)
        if raw_version is None:
            msg = (
                "The server did not report an API version; "
                "it is not Paperless-ngx or older than 1.3"
            )
            raise PaperlessUnsupportedVersionError(msg)
        try:
            api_version = int(raw_version)
        except ValueError as err:
            msg = f"The server reported an invalid API version: {raw_version!r}"
            raise PaperlessUnsupportedVersionError(msg) from err
        if api_version < MIN_API_VERSION:
            msg = (
                f"The server supports API version {api_version}, "
                f"at least {MIN_API_VERSION} is required"
            )
            raise PaperlessUnsupportedVersionError(msg)
        self._api_version = min(api_version, API_VERSION)
        self._server_version = headers.get(HEADER_SERVER_VERSION)
        _LOGGER.debug(
            "Server supports API version %s, using %s",
            api_version,
            self._api_version,
        )

    async def statistics(self) -> Statistics:
        """Return document statistics visible to the user."""
        return self._parse(Statistics, await self._get_object("statistics/"))

    async def status(self) -> Status:
        """Return the system status. Needs the system status permission."""
        return self._parse(Status, await self._get_object("status/"))

    async def remote_version(self) -> RemoteVersion:
        """Return the latest Paperless-ngx release known to the server."""
        return self._parse(RemoteVersion, await self._get_object("remote_version/"))

    async def next_asn(self) -> int:
        """Return the next free archive serial number."""
        data = await self._get("documents/next_asn/")
        if isinstance(data, bool) or not isinstance(data, int):
            msg = f"Expected an integer for the next ASN, got {data!r}"
            raise PaperlessResponseError(msg)
        return data

    async def close(self) -> None:
        """Close the session if the client created it."""
        if self._session is not None and self._close_session:
            await self._session.close()
            self._session = None
            self._close_session = False

    async def __aenter__(self) -> Self:
        """Enter the async context."""
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Close the session when leaving the async context."""
        await self.close()

    async def _get(self, path: str) -> Any:
        """Request an endpoint with the negotiated API version."""
        if self._api_version is None:
            await self.initialize()
        data, _ = await self._request("GET", path, api_version=self._api_version)
        return data

    async def _get_object(self, path: str) -> dict[str, Any]:
        """Request an endpoint that answers with a JSON object."""
        data = await self._get(path)
        if not isinstance(data, dict):
            msg = f"Expected a JSON object from {path}, got {type(data).__name__}"
            raise PaperlessResponseError(msg)
        return data

    @staticmethod
    def _parse[ModelT: DataClassDictMixin](
        model: type[ModelT], data: dict[str, Any]
    ) -> ModelT:
        """Build a model and turn parsing problems into a response error."""
        try:
            return model.from_dict(data)
        except (MissingField, InvalidFieldValue) as err:
            msg = f"Unexpected response for {model.__name__}: {err}"
            raise PaperlessResponseError(msg) from err

    async def _request(
        self, method: str, path: str, *, api_version: int | None
    ) -> tuple[Any, Mapping[str, str]]:
        """Send a request and return the decoded JSON body and the headers.

        Without an API version, the server answers with its default version.
        """
        if self._session is None:
            self._session = aiohttp.ClientSession()
            self._close_session = True

        url = self._base_url.join(URL(path))
        accept = "application/json"
        if api_version is not None:
            accept = f"{accept}; version={api_version}"
        headers = {"Accept": accept, "Authorization": f"Token {self._token}"}
        _LOGGER.debug("%s %s", method, url)
        try:
            async with asyncio.timeout(self._timeout):
                async with self._session.request(
                    method, url, headers=headers, allow_redirects=False
                ) as response:
                    body = await response.read()
        except TimeoutError as err:
            msg = f"Timeout after {self._timeout} s while requesting {url}"
            raise PaperlessTimeoutError(msg) from err
        except (aiohttp.ClientError, socket.gaierror) as err:
            msg = f"Error while requesting {url}: {err}"
            raise PaperlessConnectionError(msg) from err

        if response.status >= 400:
            raise self._error_for(response.status, body, url, api_version)
        if response.status >= 300:
            msg = (
                f"Unexpected redirect ({response.status}) from {url}; "
                "check the URL of the server"
            )
            raise PaperlessResponseError(msg, status=response.status)

        try:
            # Also raises ValueError (UnicodeDecodeError) for invalid UTF-8.
            data = json.loads(body) if body else None
        except ValueError as err:
            msg = f"Response from {url} is not valid JSON"
            raise PaperlessResponseError(msg, status=response.status) from err
        return data, response.headers

    @staticmethod
    def _error_for(
        status: int, body: bytes, url: URL, api_version: int | None
    ) -> Exception:
        """Translate an HTTP error response into an exception."""
        detail = _detail(body)
        if detail == DETAIL_INVALID_TOKEN:
            return PaperlessInvalidTokenError(
                "The API token is invalid", status=status, detail=detail
            )
        if detail == DETAIL_INACTIVE_USER:
            return PaperlessInactiveUserError(
                "The user is inactive or deleted", status=status, detail=detail
            )
        if status == 401:
            return PaperlessAuthenticationError(
                "Authentication failed", status=status, detail=detail
            )
        if status == 403:
            return PaperlessForbiddenError(
                f"Permission denied for {url}", status=status, detail=detail
            )
        if status == 404:
            return PaperlessNotFoundError(
                f"Not found: {url}", status=status, detail=detail
            )
        if status == 406:
            return PaperlessUnsupportedVersionError(
                f"The server does not accept API version {api_version}",
                status=status,
                detail=detail,
            )
        return PaperlessResponseError(
            f"Request to {url} failed with status {status}",
            status=status,
            detail=detail,
        )


def _detail(body: bytes) -> str | None:
    """Return the error detail of a response body, if there is one."""
    try:
        data = json.loads(body)
    except ValueError:
        return body.decode(errors="replace").strip() or None
    if isinstance(data, dict):
        detail = data.get("detail")
        if isinstance(detail, str):
            return detail
    return None
