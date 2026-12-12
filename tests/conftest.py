"""Common fixtures for the Paperless-ngx tests."""

from collections.abc import Callable, Generator
import copy
import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock, create_autospec, patch

import pytest
from pytest_homeassistant.common import MockConfigEntry, load_json_object_fixture
from yarl import URL

from custom_components.paperless_ngx.aiopaperless import (
    Condition,
    Correspondent,
    CorrespondentsResource,
    CustomField,
    CustomFieldsResource,
    Document,
    DocumentsResource,
    DocumentType,
    DocumentTypesResource,
    PaperlessNotFoundError,
    Profile,
    QueryResource,
    RemoteVersion,
    Statistics,
    SystemStatus,
    UiSettings,
)
from custom_components.paperless_ngx.aiopaperless._transport import Response, Transport
from custom_components.paperless_ngx.aiopaperless.models import parse_model
from custom_components.paperless_ngx.aiopaperless.query import Query
from custom_components.paperless_ngx.const import DOMAIN
from homeassistant.core import HomeAssistant

from . import setup_integration
from .const import USER_INPUT_ONE


@pytest.fixture
def mock_status_data() -> Generator[MagicMock]:
    """Return test status data."""
    return load_json_object_fixture("test_data_status.json", DOMAIN)


@pytest.fixture
def mock_remote_version_data() -> Generator[MagicMock]:
    """Return test remote version data."""
    return load_json_object_fixture("test_data_remote_version.json", DOMAIN)


@pytest.fixture
def mock_remote_version_data_unavailable() -> Generator[MagicMock]:
    """Return test remote version data."""
    return load_json_object_fixture("test_data_remote_version_unavailable.json", DOMAIN)


@pytest.fixture
def mock_statistic_data() -> Generator[MagicMock]:
    """Return test statistic data."""
    return load_json_object_fixture("test_data_statistic.json", DOMAIN)


@pytest.fixture
def mock_statistic_data_update() -> Generator[MagicMock]:
    """Return updated test statistic data."""
    return load_json_object_fixture("test_data_statistic_update.json", DOMAIN)


@pytest.fixture
def mock_profile_data() -> Generator[MagicMock]:
    """Return test profile data."""
    return load_json_object_fixture("test_data_profile.json", DOMAIN)


@pytest.fixture
def mock_ui_settings_data() -> Generator[MagicMock]:
    """Return test UI settings data."""
    return load_json_object_fixture("test_data_ui_settings.json", DOMAIN)


@pytest.fixture
def mock_inbox_data() -> dict[str, Any]:
    """Return test data of the inbox and the objects it refers to."""
    return load_json_object_fixture("test_data_inbox.json", DOMAIN)


@pytest.fixture
def mock_paperless_client() -> Generator[MagicMock]:
    """Mock the class of the Paperless-ngx client."""
    with (
        patch(
            "custom_components.paperless_ngx.PaperlessClient",
            autospec=True,
        ) as paperless_mock,
        patch(
            "custom_components.paperless_ngx.config_flow.PaperlessClient",
            new=paperless_mock,
        ),
    ):
        yield paperless_mock


@pytest.fixture(autouse=True)
def mock_paperless(
    mock_paperless_client: MagicMock,
    mock_statistic_data: MagicMock,
    mock_status_data: MagicMock,
    mock_remote_version_data: MagicMock,
    mock_profile_data: MagicMock,
    mock_ui_settings_data: MagicMock,
    mock_inbox_data: dict[str, Any],
    document_server: DocumentServer,
) -> AsyncMock:
    """Mock the Paperless-ngx client."""
    paperless = mock_paperless_client.return_value

    paperless.server_url = URL("http://paperless.example.com/")
    paperless.server_version = "2.3.0"
    paperless.profile = Profile.from_dict(mock_profile_data)
    paperless.initialize.return_value = None
    paperless.documents = _resource(DocumentsResource)
    paperless.documents.next_asn.return_value = 100
    paperless.documents.to_list.return_value = [
        document_server.load(item) for item in mock_inbox_data["documents"]
    ]
    paperless.documents.get.side_effect = document_server.get
    paperless.correspondents = _resource(CorrespondentsResource)
    paperless.correspondents.to_list.return_value = [
        Correspondent.from_dict(item) for item in mock_inbox_data["correspondents"]
    ]
    paperless.document_types = _resource(DocumentTypesResource)
    paperless.document_types.to_list.return_value = [
        DocumentType.from_dict(item) for item in mock_inbox_data["document_types"]
    ]
    paperless.custom_fields = _resource(CustomFieldsResource)
    paperless.custom_fields.to_list.return_value = [
        CustomField.from_dict(item) for item in mock_inbox_data["custom_fields"]
    ]
    paperless.statistics.return_value = Statistics.from_dict(mock_statistic_data)
    paperless.system_status.return_value = SystemStatus.from_dict(mock_status_data)
    paperless.remote_version.return_value = RemoteVersion.from_dict(
        mock_remote_version_data
    )
    paperless.ui_settings.return_value = UiSettings.from_dict(mock_ui_settings_data)

    return paperless


class _MockQuery:
    """A query of a mocked resource that records itself when it is run."""

    def __init__(self, resource: MagicMock, query: Query[Any, Any]) -> None:
        """Wrap a real query of the resource."""
        self._resource = resource
        self._query = query

    def where(self, predicate: Callable[[Any], Condition]) -> _MockQuery:
        """Return the query with another condition."""
        return _MockQuery(self._resource, self._query.where(predicate))

    def order_by(self, key: Callable[[Any], Any]) -> _MockQuery:
        """Return the query with a sort order."""
        return _MockQuery(self._resource, self._query.order_by(key))

    def limit(self, count: int) -> _MockQuery:
        """Return the query with a limit."""
        return _MockQuery(self._resource, self._query.limit(count))

    async def to_list(self) -> Any:
        """Record the query and return the result set for the resource."""
        self._resource.run_queries.append(self._query)
        return await self._resource.to_list()


def _resource(resource_class: type[QueryResource[Any, Any, Any]]) -> MagicMock:
    """Return a mocked resource whose queries are built by the real classes.

    where(), order_by() and limit() return a query that records itself when
    to_list() runs it and returns the result of the resource's to_list(), so
    tests set the result with to_list(), and query_params() returns the
    parameters of the query.
    """
    resource = create_autospec(resource_class, instance=True)
    resource.run_queries = []
    query = resource_class(MagicMock()).query()
    resource.where.side_effect = _MockQuery(resource, query).where
    resource.order_by.side_effect = _MockQuery(resource, query).order_by
    resource.limit.side_effect = _MockQuery(resource, query).limit
    return resource


def query_params(resource: MagicMock) -> dict[str, Any] | None:
    """Return the request parameters of the last query run on a mocked resource.

    The limit of the query, if it has one, is returned as "limit". Returns
    None if the query matches no object, so it sends no request.
    """
    query: Query[Any, Any] = resource.run_queries[-1]
    # The request parameters are internal to the query.
    params: dict[str, Any] | None = query._params()  # noqa: SLF001
    limit = query._limit  # noqa: SLF001
    if params is not None and limit is not None:
        params["limit"] = limit
    return params


class DocumentServer:
    """Answers requests about single documents like Paperless-ngx.

    documents holds the documents as the server sends them, by ID. get() of
    the mocked documents resource returns them loaded through this server,
    so their save() sends its changes here. requests lists the method, path
    and body of every request.
    """

    def __init__(self, inbox_data: dict[str, Any]) -> None:
        """Initialize the server with the documents of the inbox."""
        self.documents: dict[int, dict[str, Any]] = {
            item["id"]: copy.deepcopy(item) for item in inbox_data["documents"]
        }
        self.inbox_tags = {
            tag["id"] for tag in inbox_data["tags"] if tag["is_inbox_tag"]
        }
        self.requests: list[tuple[str, str, Any]] = []
        self.transport = create_autospec(Transport, instance=True)
        self.transport.request.side_effect = self._request
        # Copies of documents share the transport, like the real one.
        self.transport.__deepcopy__.return_value = self.transport

    def load(self, data: dict[str, Any]) -> Document:
        """Return a document loaded through the server."""
        return parse_model(Document, copy.deepcopy(data), transport=self.transport)

    async def get(self, document_id: int) -> Document:
        """Return a document as documents.get() loads it."""
        if (data := self.documents.get(document_id)) is None:
            raise PaperlessNotFoundError
        return self.load(data)

    async def _request(
        self, method: str, path: str, *, json_body: Any = None, **kwargs: Any
    ) -> Response:
        """Change a document like the server and return the response."""
        self.requests.append((method, path, json_body))
        assert method == "PATCH"
        if (data := self.documents.get(int(path.split("/")[1]))) is None:
            raise PaperlessNotFoundError
        body = dict(json_body)
        if body.pop("remove_inbox_tags", False):
            # Inbox tags that the change adds stay.
            added = set(body.get("tags", [])) - set(data["tags"])
            body["tags"] = [
                tag
                for tag in body.get("tags", data["tags"])
                if tag not in self.inbox_tags or tag in added
            ]
        data.update(body)
        # Responses to changes carry the full permissions instead.
        response = {
            key: value for key, value in data.items() if key != "user_can_change"
        }
        return Response(
            url=URL(f"http://paperless.example.com/api/{path}"),
            status=200,
            headers={},
            body=json.dumps(response).encode(),
        )


@pytest.fixture
def document_server(mock_inbox_data: dict[str, Any]) -> DocumentServer:
    """Return the server that answers requests about single documents."""
    return DocumentServer(mock_inbox_data)


@pytest.fixture
def mock_options() -> dict[str, Any]:
    """Return the options of the mocked config entry."""
    return {}


@pytest.fixture
def mock_config_entry(mock_options: dict[str, Any]) -> MockConfigEntry:
    """Return the default mocked config entry."""
    return MockConfigEntry(
        entry_id="0KLG00V55WEVTJ0CJHM0GADNGH",
        title="Paperless-ngx",
        domain=DOMAIN,
        data=USER_INPUT_ONE,
        options=mock_options,
    )


@pytest.fixture
async def init_integration(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_paperless: MagicMock
) -> MockConfigEntry:
    """Set up the Paperless-ngx integration for testing."""
    await setup_integration(hass, mock_config_entry)

    return mock_config_entry
