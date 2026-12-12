"""Common fixtures for the Paperless-ngx tests."""

from collections.abc import Generator
from unittest.mock import AsyncMock, MagicMock, create_autospec, patch

import pytest
from pytest_homeassistant.common import MockConfigEntry, load_json_object_fixture
from yarl import URL

from custom_components.paperless_ngx.aiopaperless import (
    DocumentsResource,
    Profile,
    RemoteVersion,
    Statistics,
    SystemStatus,
    UiSettings,
)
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


@pytest.fixture(autouse=True)
def mock_paperless(
    mock_statistic_data: MagicMock,
    mock_status_data: MagicMock,
    mock_remote_version_data: MagicMock,
    mock_profile_data: MagicMock,
    mock_ui_settings_data: MagicMock,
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
        paperless.documents = create_autospec(DocumentsResource, instance=True)
        paperless.documents.next_asn.return_value = 100
        paperless.statistics.return_value = Statistics.from_dict(mock_statistic_data)
        paperless.system_status.return_value = SystemStatus.from_dict(mock_status_data)
        paperless.remote_version.return_value = RemoteVersion.from_dict(
            mock_remote_version_data
        )
        paperless.ui_settings.return_value = UiSettings.from_dict(mock_ui_settings_data)

        yield paperless


@pytest.fixture
def mock_config_entry() -> MockConfigEntry:
    """Return the default mocked config entry."""
    return MockConfigEntry(
        entry_id="0KLG00V55WEVTJ0CJHM0GADNGH",
        title="Paperless-ngx",
        domain=DOMAIN,
        data=USER_INPUT_ONE,
    )


@pytest.fixture
async def init_integration(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_paperless: MagicMock
) -> MockConfigEntry:
    """Set up the Paperless-ngx integration for testing."""
    await setup_integration(hass, mock_config_entry)

    return mock_config_entry
