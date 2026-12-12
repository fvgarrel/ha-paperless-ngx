"""Client for the Paperless-ngx REST API."""

from types import TracebackType
from typing import Self, override

import aiohttp
from yarl import URL

from ._transport import Transport
from .bulk import wait_for_task
from .const import (
    API_VERSION,
    DEFAULT_TIMEOUT,
    HEADER_API_VERSION,
    HEADER_SERVER_VERSION,
)
from .exceptions import PaperlessUnsupportedVersionError
from .models import (
    Profile,
    RemoteVersion,
    Statistics,
    SystemStatus,
    UiSettings,
    parse_model,
)
from .resources import (
    CorrespondentsResource,
    CustomFieldsResource,
    DocumentsResource,
    DocumentTypesResource,
    TagsResource,
)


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

    Every request uses API version 10, which Paperless-ngx supports since 3.0.
    initialize() checks that the server supports it.

    Endpoints that return a single object are methods of the client.
    Endpoints of a collection are grouped in resources, such as documents.
    """

    def __init__(
        self,
        url: str | URL,
        token: str,
        *,
        session: aiohttp.ClientSession | None = None,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        """Initialize the client.

        Raises ValueError if url is not an absolute http or https URL.
        """
        self._transport = Transport(
            _api_url(url), token, session=session, timeout=timeout
        )
        self._documents = DocumentsResource(self._transport)
        self._tags = TagsResource(self._transport)
        self._correspondents = CorrespondentsResource(self._transport)
        self._document_types = DocumentTypesResource(self._transport)
        self._custom_fields = CustomFieldsResource(self._transport)
        self._api_version: int | None = None
        self._server_version: str | None = None
        self._profile: Profile | None = None

    @override
    def __repr__(self) -> str:
        """Return a representation without the token."""
        return f"{type(self).__name__}(base_url={str(self.base_url)!r})"

    @property
    def base_url(self) -> URL:
        """Return the base URL of the API."""
        return self._transport.base_url

    @property
    def server_url(self) -> URL:
        """Return the URL of the Paperless-ngx web interface."""
        return self.base_url.with_path(self.base_url.path.removesuffix("api/"))

    @property
    def api_version(self) -> int | None:
        """Return the newest API version of the server, known after initialize()."""
        return self._api_version

    @property
    def server_version(self) -> str | None:
        """Return the Paperless-ngx version, known after initialize()."""
        return self._server_version

    @property
    def profile(self) -> Profile | None:
        """Return the profile of the user of the token, known after initialize()."""
        return self._profile

    @property
    def documents(self) -> DocumentsResource:
        """Return the endpoints below /api/documents/."""
        return self._documents

    @property
    def tags(self) -> TagsResource:
        """Return the endpoints below /api/tags/."""
        return self._tags

    @property
    def correspondents(self) -> CorrespondentsResource:
        """Return the endpoints below /api/correspondents/."""
        return self._correspondents

    @property
    def document_types(self) -> DocumentTypesResource:
        """Return the endpoints below /api/document_types/."""
        return self._document_types

    @property
    def custom_fields(self) -> CustomFieldsResource:
        """Return the endpoints below /api/custom_fields/."""
        return self._custom_fields

    async def initialize(self) -> None:
        """Check connection, credentials and the API version of the server.

        Raises PaperlessUnsupportedVersionError if the server does not
        support API version 10, i.e. Paperless-ngx is older than 3.0.

        The profile endpoint is used because every authenticated user may
        read it. The API root only redirects to the API documentation.
        Afterwards, the profile property holds the profile of the user.
        """
        response = await self._transport.request("GET", "profile/")
        raw_version = response.headers.get(HEADER_API_VERSION)
        if raw_version is None:
            msg = (
                "The server did not report an API version; "
                "it is not Paperless-ngx or older than 3.0"
            )
            raise PaperlessUnsupportedVersionError(msg)
        try:
            api_version = int(raw_version)
        except ValueError as err:
            msg = f"The server reported an invalid API version: {raw_version!r}"
            raise PaperlessUnsupportedVersionError(msg) from err
        if api_version < API_VERSION:
            msg = (
                f"The server supports API version {api_version}, "
                f"{API_VERSION} (Paperless-ngx 3.0) is required"
            )
            raise PaperlessUnsupportedVersionError(msg)
        profile = parse_model(Profile, response.json())
        self._api_version = api_version
        self._server_version = response.headers.get(HEADER_SERVER_VERSION)
        self._profile = profile

    async def statistics(self) -> Statistics:
        """Return document statistics visible to the user."""
        return await self._transport.get_model(Statistics, "statistics/")

    async def system_status(self) -> SystemStatus:
        """Return the system status. Needs the system status permission."""
        return await self._transport.get_model(SystemStatus, "status/")

    async def remote_version(self) -> RemoteVersion:
        """Return the latest Paperless-ngx release known to the server."""
        return await self._transport.get_model(RemoteVersion, "remote_version/")

    async def ui_settings(self) -> UiSettings:
        """Return the web interface settings and the user of the token.

        This is the only endpoint that reports the username. It needs the
        permission to view UI settings.
        """
        return await self._transport.get_model(UiSettings, "ui_settings/")

    async def wait_for_task(self, task_id: str) -> None:
        """Wait until a task on the server, such as a bulk edit, has finished.

        Use it for the task IDs that update() or delete() of a document query
        return with wait=False. Raises PaperlessTaskError if the task failed
        or was revoked. Needs the permission to view tasks. Wrap it in
        asyncio.timeout() to limit the wait.
        """
        await wait_for_task(self._transport, task_id)

    async def close(self) -> None:
        """Close the session if the client created it."""
        await self._transport.close()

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
