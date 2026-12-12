"""Common fixtures for the Paperless-ngx tests."""

from collections.abc import Awaitable, Callable, Generator, Iterable
from dataclasses import replace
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
    CustomFieldInstance,
    CustomFieldsResource,
    Document,
    DocumentsResource,
    DocumentType,
    DocumentTypesResource,
    Profile,
    RemoteVersion,
    Statistics,
    SystemStatus,
    UiSettings,
)
from custom_components.paperless_ngx.aiopaperless.fields import compile_conditions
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


@pytest.fixture(autouse=True)
def mock_paperless(
    mock_statistic_data: MagicMock,
    mock_status_data: MagicMock,
    mock_remote_version_data: MagicMock,
    mock_profile_data: MagicMock,
    mock_ui_settings_data: MagicMock,
    mock_inbox_data: dict[str, Any],
) -> Generator[AsyncMock]:
    """Mock the Paperless-ngx client."""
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
        paperless = paperless_mock.return_value

        paperless.server_url = URL("http://paperless.example.com/")
        paperless.server_version = "2.3.0"
        paperless.profile = Profile.from_dict(mock_profile_data)
        paperless.initialize.return_value = None
        paperless.documents = _resource(DocumentsResource)
        paperless.documents.next_asn.return_value = 100
        paperless.documents.to_list.return_value = [
            Document.from_dict(item) for item in mock_inbox_data["documents"]
        ]
        paperless.documents.update.side_effect = _update_document(mock_inbox_data)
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

        yield paperless


def _resource(resource_class: type) -> MagicMock:
    """Return a mocked resource whose queries return the resource itself.

    where(), order_by() and limit() return the mock, so tests set the result
    of a query with to_list(), and query_params() returns its parameters.
    """
    resource = create_autospec(resource_class, instance=True)
    resource.where.return_value = resource
    resource.order_by.return_value = resource
    resource.limit.return_value = resource
    return resource


def query_params(resource: MagicMock, fields: object) -> dict[str, Any] | None:
    """Return the parameters of the last query of a mocked resource.

    The lambdas of the last where() and order_by() calls get the fields of
    the model. Returns None if the condition matches no object.
    """
    conditions: list[Condition] = [
        call.args[0](fields) for call in resource.where.call_args_list[-1:]
    ]
    params: dict[str, Any] | None = compile_conditions(conditions)
    if params is not None and resource.order_by.call_args is not None:
        keys = resource.order_by.call_args.args[0](fields)
        params["ordering"] = [
            str(key) for key in (keys if isinstance(keys, tuple) else (keys,))
        ]
    return params


def _update_document(
    inbox_data: dict[str, Any],
) -> Callable[..., Awaitable[Document]]:
    """Return a stand-in for documents.update that answers like the server."""
    inbox_tags = {tag["id"] for tag in inbox_data["tags"] if tag["is_inbox_tag"]}

    async def update(
        document_id: int,
        *,
        title: str | None = None,
        tags: list[int] | None = None,
        custom_fields: Iterable[CustomFieldInstance] | None = None,
        remove_inbox_tags: bool = False,
    ) -> Document:
        document = next(
            Document.from_dict(item)
            for item in inbox_data["documents"]
            if item["id"] == document_id
        )
        new_tags = document.tags if tags is None else list(tags)
        if remove_inbox_tags:
            new_tags = [tag for tag in new_tags if tag not in inbox_tags]
        # Responses to changes carry the full permissions instead.
        return replace(
            document,
            title=document.title if title is None else title,
            tags=new_tags,
            custom_fields=(
                document.custom_fields if custom_fields is None else list(custom_fields)
            ),
            user_can_change=None,
        )

    return update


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
