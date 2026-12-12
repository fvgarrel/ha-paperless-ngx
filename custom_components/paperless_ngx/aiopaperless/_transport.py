"""HTTP transport shared by all endpoints of the Paperless-ngx client."""

import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import json
import logging
import socket
from typing import Any

import aiohttp
from mashumaro.exceptions import InvalidFieldValue, MissingField
from yarl import URL

from .const import API_VERSION, DETAIL_INACTIVE_USER, DETAIL_INVALID_TOKEN
from .exceptions import (
    PaperlessAuthenticationError,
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
)
from .models import PaperlessModel

_LOGGER = logging.getLogger(__package__)

type QueryValue = str | int | float | bool | Sequence[str | int] | None
type Query = Mapping[str, QueryValue]


@dataclass(frozen=True, kw_only=True, slots=True)
class Response:
    """A successful HTTP response."""

    url: URL
    status: int
    headers: Mapping[str, str]
    body: bytes

    def json(self) -> Any:
        """Return the decoded JSON body, or None for an empty body."""
        if not self.body:
            return None
        try:
            # Also raises ValueError (UnicodeDecodeError) for invalid UTF-8.
            return json.loads(self.body)
        except ValueError as err:
            msg = f"Response from {self.url} is not valid JSON"
            raise PaperlessResponseError(msg, status=self.status) from err


def encode_query(query: Query) -> dict[str, str]:
    """Encode query parameters the way Paperless-ngx expects them.

    Booleans become ``true`` or ``false``, sequences become comma-separated
    lists (as used by the ``__in`` and ``__all`` filters) and None values
    are left out.
    """
    encoded: dict[str, str] = {}
    for key, value in query.items():
        if value is None:
            continue
        if isinstance(value, bool):
            encoded[key] = "true" if value else "false"
        elif isinstance(value, str | int | float):
            encoded[key] = str(value)
        else:
            encoded[key] = ",".join(str(item) for item in value)
    return encoded


def parse_model[ModelT: PaperlessModel](model: type[ModelT], data: Any) -> ModelT:
    """Build a model from a JSON object, or raise a response error."""
    if not isinstance(data, dict):
        msg = f"Expected a JSON object for {model.__name__}, got {type(data).__name__}"
        raise PaperlessResponseError(msg)
    try:
        return model.from_dict(data)
    except (MissingField, InvalidFieldValue) as err:
        msg = f"Unexpected response for {model.__name__}: {err}"
        raise PaperlessResponseError(msg) from err


class Transport:
    """Send authenticated requests to the API and translate errors.

    Uses the session it is given, or creates its own and closes it in
    close().
    """

    def __init__(
        self,
        base_url: URL,
        token: str,
        *,
        session: aiohttp.ClientSession | None,
        timeout: float,
    ) -> None:
        """Initialize the transport for the API at base_url."""
        self.base_url = base_url
        self._token = token
        self._session = session
        self._close_session = False
        self._timeout = timeout

    async def request(
        self,
        method: str,
        path: str,
        *,
        query: Query | None = None,
        json_body: Any = None,
        data: Any = None,
        timeout: float | None = None,
    ) -> Response:
        """Send a request to a path below the API base URL.

        json_body is sent as JSON, data as form data (e.g. aiohttp.FormData
        for uploads). timeout overrides the default of the client.
        Raises a PaperlessError for errors, redirects and network problems.
        """
        if self._session is None:
            self._session = aiohttp.ClientSession()
            self._close_session = True

        url = self.base_url.join(URL(path))
        if query:
            url = url.with_query(encode_query(query))
        headers = {
            "Accept": f"application/json; version={API_VERSION}",
            "Authorization": f"Token {self._token}",
        }
        timeout = self._timeout if timeout is None else timeout
        _LOGGER.debug("%s %s", method, url)
        try:
            async with asyncio.timeout(timeout):
                async with self._session.request(
                    method,
                    url,
                    headers=headers,
                    json=json_body,
                    data=data,
                    allow_redirects=False,
                ) as response:
                    body = await response.read()
        except TimeoutError as err:
            msg = f"Timeout after {timeout} s while requesting {url}"
            raise PaperlessTimeoutError(msg) from err
        except (aiohttp.ClientError, socket.gaierror) as err:
            msg = f"Error while requesting {url}: {err}"
            raise PaperlessConnectionError(msg) from err

        if response.status >= 400:
            raise _error_for(response.status, body, url)
        if response.status >= 300:
            msg = (
                f"Unexpected redirect ({response.status}) from {url}; "
                "check the URL of the server"
            )
            raise PaperlessResponseError(msg, status=response.status)
        return Response(
            url=url, status=response.status, headers=response.headers, body=body
        )

    async def get_json(self, path: str, *, query: Query | None = None) -> Any:
        """Send a GET request and return the decoded JSON body."""
        return (await self.request("GET", path, query=query)).json()

    async def get_model[ModelT: PaperlessModel](
        self, model: type[ModelT], path: str, *, query: Query | None = None
    ) -> ModelT:
        """Send a GET request and parse the JSON object into a model."""
        return parse_model(model, await self.get_json(path, query=query))

    async def close(self) -> None:
        """Close the session if the transport created it."""
        if self._session is not None and self._close_session:
            await self._session.close()
            self._session = None
            self._close_session = False


def _error_for(status: int, body: bytes, url: URL) -> PaperlessError:
    """Translate an HTTP error response into an exception."""
    data, detail = _error_body(body)
    if detail == DETAIL_INVALID_TOKEN:
        return PaperlessInvalidTokenError(
            "The API token is invalid", status=status, detail=detail
        )
    if detail == DETAIL_INACTIVE_USER:
        return PaperlessInactiveUserError(
            "The user is inactive or deleted", status=status, detail=detail
        )
    if status == 400 and isinstance(data, dict):
        return PaperlessValidationError(
            f"The server rejected the request to {url}: {data}",
            status=status,
            detail=detail,
            errors=data,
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
        return PaperlessNotFoundError(f"Not found: {url}", status=status, detail=detail)
    if status == 406:
        return PaperlessUnsupportedVersionError(
            f"The server does not accept API version {API_VERSION}; "
            "Paperless-ngx 3.0 or newer is required",
            status=status,
            detail=detail,
        )
    return PaperlessResponseError(
        f"Request to {url} failed with status {status}",
        status=status,
        detail=detail,
    )


def _error_body(body: bytes) -> tuple[Any, str | None]:
    """Return the decoded JSON of an error body and its detail text."""
    try:
        data = json.loads(body)
    except ValueError:
        return None, body.decode(errors="replace").strip() or None
    if isinstance(data, dict) and isinstance(detail := data.get("detail"), str):
        return data, detail
    return data, None
