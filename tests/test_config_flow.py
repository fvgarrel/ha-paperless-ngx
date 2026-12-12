"""Tests for the Paperless-ngx config flow."""

from collections.abc import Generator
from unittest.mock import ANY, AsyncMock, MagicMock, call

import pytest
from pytest_homeassistant.common import MockConfigEntry, patch

from custom_components.paperless_ngx.aiopaperless import (
    PaperlessConnectionError,
    PaperlessForbiddenError,
    PaperlessInactiveUserError,
    PaperlessInvalidTokenError,
    PaperlessResponseError,
    PaperlessUnsupportedVersionError,
)
from custom_components.paperless_ngx.const import DOMAIN
from homeassistant import config_entries
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_API_KEY, CONF_URL
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from .const import USER_INPUT_ONE, USER_INPUT_REAUTH, USER_INPUT_TWO

ENTRY_TITLE = "Jane @ paperless.example.com"
NO_FIRST_NAME = {"email": "jane@example.com", "first_name": "", "last_name": "Doe"}


@pytest.fixture(autouse=True)
def mock_setup_entry() -> Generator[AsyncMock]:
    """Override async_setup_entry."""
    with patch(
        "custom_components.paperless_ngx.async_setup_entry", return_value=None
    ) as mock_setup_entry:
        yield mock_setup_entry


async def test_full_config_flow(hass: HomeAssistant, mock_paperless: AsyncMock) -> None:
    """Test registering an integration and finishing flow works."""

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )

    assert result["flow_id"]
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        USER_INPUT_ONE,
    )

    config_entry = result["result"]
    assert config_entry.title == ENTRY_TITLE
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert config_entry.data == USER_INPUT_ONE
    mock_paperless.ui_settings.assert_not_called()


@pytest.mark.parametrize("mock_profile_data", [NO_FIRST_NAME])
async def test_config_flow_title_username(hass: HomeAssistant) -> None:
    """Test the title uses the username if the user has no first name."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        USER_INPUT_ONE,
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "homeassistant @ paperless.example.com"


@pytest.mark.parametrize("mock_profile_data", [NO_FIRST_NAME])
@pytest.mark.parametrize(
    "side_effect",
    [PaperlessForbiddenError(), PaperlessConnectionError()],
    ids=["forbidden", "cannot_connect"],
)
async def test_config_flow_title_host(
    hass: HomeAssistant,
    mock_paperless: AsyncMock,
    side_effect: Exception,
) -> None:
    """Test the title is the host without first name and username."""
    mock_paperless.ui_settings.side_effect = side_effect

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        USER_INPUT_ONE,
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "paperless.example.com"
    assert result["data"] == USER_INPUT_ONE


@pytest.mark.usefixtures("mock_setup_entry")
async def test_full_reauth_flow(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Test reauth an integration and finishing flow works."""

    mock_config_entry.add_to_hass(hass)

    reauth_flow = await mock_config_entry.start_reauth_flow(hass)
    assert reauth_flow["type"] is FlowResultType.FORM
    assert reauth_flow["step_id"] == "reauth_confirm"

    result_configure = await hass.config_entries.flow.async_configure(
        reauth_flow["flow_id"], USER_INPUT_REAUTH
    )

    assert result_configure["type"] is FlowResultType.ABORT
    assert result_configure["reason"] == "reauth_successful"
    assert mock_config_entry.data[CONF_API_KEY] == USER_INPUT_REAUTH[CONF_API_KEY]
    assert mock_config_entry.title == "Paperless-ngx"


@pytest.mark.usefixtures("mock_setup_entry")
async def test_full_reconfigure_flow(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Test reconfigure an integration and finishing flow works."""

    mock_config_entry.add_to_hass(hass)

    reconfigure_flow = await mock_config_entry.start_reconfigure_flow(hass)
    assert reconfigure_flow["type"] is FlowResultType.FORM
    assert reconfigure_flow["step_id"] == "reconfigure"

    result_configure = await hass.config_entries.flow.async_configure(
        reconfigure_flow["flow_id"],
        USER_INPUT_TWO,
    )

    assert result_configure["type"] is FlowResultType.ABORT
    assert result_configure["reason"] == "reconfigure_successful"
    assert mock_config_entry.data == USER_INPUT_TWO
    assert mock_config_entry.title == "Paperless-ngx"


async def test_config_flow_invalid_url(hass: HomeAssistant) -> None:
    """Test user step shows an error for a URL the client rejects."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_USER},
    )

    with patch(
        "custom_components.paperless_ngx.config_flow.PaperlessClient",
        side_effect=ValueError("Not an absolute http or https URL"),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            user_input={**USER_INPUT_ONE, CONF_URL: "ftp://paperless.example.com"},
        )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == {CONF_URL: "cannot_connect"}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input=USER_INPUT_ONE,
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.parametrize(
    ("entered", "expected_url"),
    [
        ("paperless.example.com", "https://paperless.example.com"),
        (
            " paperless.example.com:8000/paperless ",
            "https://paperless.example.com:8000/paperless",
        ),
        ("192.168.69.16:8000", "https://192.168.69.16:8000"),
        ("fd00::16", "https://[fd00::16]"),
        ("[fd00::16]:8000", "https://[fd00::16]:8000"),
        (" https://paperless.example.com ", "https://paperless.example.com"),
        ("HTTP://paperless.example.com", "HTTP://paperless.example.com"),
    ],
)
async def test_config_flow_host(
    hass: HomeAssistant,
    mock_paperless_client: MagicMock,
    entered: str,
    expected_url: str,
) -> None:
    """Test a host is tried with https first, and a URL is used as entered."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {**USER_INPUT_ONE, CONF_URL: entered},
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == ENTRY_TITLE
    assert result["data"] == {**USER_INPUT_ONE, CONF_URL: expected_url}
    assert mock_paperless_client.call_args_list == [
        call(expected_url, USER_INPUT_ONE[CONF_API_KEY], session=ANY)
    ]


async def test_config_flow_host_http_fallback(
    hass: HomeAssistant,
    mock_paperless_client: MagicMock,
    mock_paperless: AsyncMock,
) -> None:
    """Test a host is tried with http if https cannot reach the server."""
    mock_paperless.initialize.side_effect = [PaperlessConnectionError(), None]

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {**USER_INPUT_ONE, CONF_URL: "paperless.example.com:8000"},
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == ENTRY_TITLE
    assert result["data"] == {
        **USER_INPUT_ONE,
        CONF_URL: "http://paperless.example.com:8000",
    }
    assert mock_paperless_client.call_args_list == [
        call("https://paperless.example.com:8000", "12345678", session=ANY),
        call("http://paperless.example.com:8000", "12345678", session=ANY),
    ]


@pytest.mark.parametrize(
    ("entered", "side_effect", "expected_error"),
    [
        (
            "paperless.example.com",
            PaperlessInvalidTokenError(),
            {CONF_API_KEY: "invalid_api_key"},
        ),
        (
            "paperless.example.com",
            PaperlessUnsupportedVersionError(),
            {CONF_URL: "unsupported_version"},
        ),
        (
            "https://paperless.example.com",
            PaperlessConnectionError(),
            {CONF_URL: "cannot_connect"},
        ),
    ],
    ids=["host_invalid_api_key", "host_unsupported_version", "url_cannot_connect"],
)
async def test_config_flow_no_http_fallback(
    hass: HomeAssistant,
    mock_paperless_client: MagicMock,
    mock_paperless: AsyncMock,
    entered: str,
    side_effect: Exception,
    expected_error: dict[str, str],
) -> None:
    """Test http is not tried if the server answers or the URL has a scheme."""
    mock_paperless.initialize.side_effect = side_effect

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {**USER_INPUT_ONE, CONF_URL: entered},
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == expected_error
    assert mock_paperless_client.call_args_list == [
        call("https://paperless.example.com", "12345678", session=ANY)
    ]


@pytest.mark.parametrize(
    ("side_effect", "expected_error"),
    [
        (PaperlessConnectionError(), {CONF_URL: "cannot_connect"}),
        (PaperlessInvalidTokenError(), {CONF_API_KEY: "invalid_api_key"}),
    ],
)
async def test_config_flow_host_http_fallback_error(
    hass: HomeAssistant,
    mock_paperless_client: MagicMock,
    mock_paperless: AsyncMock,
    side_effect: Exception,
    expected_error: dict[str, str],
) -> None:
    """Test the error of http is shown if neither https nor http works."""
    mock_paperless.initialize.side_effect = [PaperlessConnectionError(), side_effect]

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {**USER_INPUT_ONE, CONF_URL: "paperless.example.com"},
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == expected_error
    assert len(mock_paperless_client.call_args_list) == 2

    mock_paperless.initialize.side_effect = None

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {**USER_INPUT_ONE, CONF_URL: "paperless.example.com"},
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_URL] == "https://paperless.example.com"


@pytest.mark.parametrize(
    ("side_effect", "expected_error"),
    [
        (PaperlessConnectionError(), {CONF_URL: "cannot_connect"}),
        (PaperlessInvalidTokenError(), {CONF_API_KEY: "invalid_api_key"}),
        (PaperlessInactiveUserError(), {CONF_API_KEY: "user_inactive_or_deleted"}),
        (PaperlessForbiddenError(), {CONF_API_KEY: "forbidden"}),
        (PaperlessUnsupportedVersionError(), {CONF_URL: "unsupported_version"}),
        (PaperlessResponseError(), {CONF_URL: "cannot_connect"}),
        (Exception("BOOM!"), {"base": "unknown"}),
    ],
)
async def test_config_flow_error_handling(
    hass: HomeAssistant,
    mock_paperless: AsyncMock,
    side_effect: Exception,
    expected_error: dict[str, str],
) -> None:
    """Test user step shows correct error for various client initialization issues."""
    mock_paperless.initialize.side_effect = side_effect

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_USER},
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input=USER_INPUT_ONE,
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == expected_error

    mock_paperless.initialize.side_effect = None

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input=USER_INPUT_ONE,
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == ENTRY_TITLE
    assert result["data"] == USER_INPUT_ONE


@pytest.mark.parametrize(
    ("side_effect", "expected_error"),
    [
        (PaperlessConnectionError(), {CONF_URL: "cannot_connect"}),
        (PaperlessInvalidTokenError(), {CONF_API_KEY: "invalid_api_key"}),
        (PaperlessInactiveUserError(), {CONF_API_KEY: "user_inactive_or_deleted"}),
        (PaperlessForbiddenError(), {CONF_API_KEY: "forbidden"}),
        (PaperlessUnsupportedVersionError(), {CONF_URL: "unsupported_version"}),
        (Exception("BOOM!"), {"base": "unknown"}),
    ],
)
async def test_reauth_flow_error_handling(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_paperless: AsyncMock,
    side_effect: Exception,
    expected_error: str,
) -> None:
    """Test reauth flow with various initialization errors."""

    mock_config_entry.add_to_hass(hass)
    mock_paperless.initialize.side_effect = side_effect

    reauth_flow = await mock_config_entry.start_reauth_flow(hass)
    assert reauth_flow["type"] is FlowResultType.FORM
    assert reauth_flow["step_id"] == "reauth_confirm"

    result_configure = await hass.config_entries.flow.async_configure(
        reauth_flow["flow_id"], USER_INPUT_REAUTH
    )

    await hass.async_block_till_done()

    assert result_configure["type"] is FlowResultType.FORM
    assert result_configure["errors"] == expected_error

    mock_paperless.initialize.side_effect = None

    result_configure = await hass.config_entries.flow.async_configure(
        reauth_flow["flow_id"], USER_INPUT_REAUTH
    )

    assert result_configure["type"] is FlowResultType.ABORT
    assert result_configure["reason"] == "reauth_successful"


@pytest.mark.parametrize(
    ("side_effect", "expected_error"),
    [
        (PaperlessConnectionError(), {CONF_URL: "cannot_connect"}),
        (PaperlessInvalidTokenError(), {CONF_API_KEY: "invalid_api_key"}),
        (PaperlessInactiveUserError(), {CONF_API_KEY: "user_inactive_or_deleted"}),
        (PaperlessForbiddenError(), {CONF_API_KEY: "forbidden"}),
        (PaperlessUnsupportedVersionError(), {CONF_URL: "unsupported_version"}),
        (Exception("BOOM!"), {"base": "unknown"}),
    ],
)
async def test_reconfigure_flow_error_handling(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_paperless: AsyncMock,
    side_effect: Exception,
    expected_error: str,
) -> None:
    """Test reconfigure flow with various initialization errors."""

    mock_config_entry.add_to_hass(hass)
    mock_paperless.initialize.side_effect = side_effect

    reauth_flow = await mock_config_entry.start_reconfigure_flow(hass)
    assert reauth_flow["type"] is FlowResultType.FORM
    assert reauth_flow["step_id"] == "reconfigure"

    result_configure = await hass.config_entries.flow.async_configure(
        reauth_flow["flow_id"],
        USER_INPUT_TWO,
    )

    await hass.async_block_till_done()

    assert result_configure["type"] is FlowResultType.FORM
    assert result_configure["errors"] == expected_error

    mock_paperless.initialize.side_effect = None

    result_configure = await hass.config_entries.flow.async_configure(
        reauth_flow["flow_id"],
        USER_INPUT_TWO,
    )

    assert result_configure["type"] is FlowResultType.ABORT
    assert result_configure["reason"] == "reconfigure_successful"


async def test_config_already_exists(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Test we only allow a single config flow."""
    mock_config_entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_USER},
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input=USER_INPUT_ONE,
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


@pytest.mark.usefixtures("mock_setup_entry")
async def test_config_already_exists_reconfigure(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Test we only allow a single config if reconfiguring an entry."""
    mock_config_entry.add_to_hass(hass)
    mock_config_entry_two = MockConfigEntry(
        entry_id="J87G00V55WEVTJ0CJHM0GADBH5",
        title="Paperless-ngx - Two",
        domain=DOMAIN,
        data=USER_INPUT_TWO,
    )
    mock_config_entry_two.add_to_hass(hass)

    reconfigure_flow = await mock_config_entry_two.start_reconfigure_flow(hass)
    assert reconfigure_flow["type"] is FlowResultType.FORM
    assert reconfigure_flow["step_id"] == "reconfigure"

    result_configure = await hass.config_entries.flow.async_configure(
        reconfigure_flow["flow_id"],
        USER_INPUT_ONE,
    )

    assert result_configure["type"] is FlowResultType.ABORT
    assert result_configure["reason"] == "already_configured"


@pytest.mark.parametrize(
    "existing_url", ["https://paperless.example.com", "http://paperless.example.com"]
)
async def test_config_already_exists_host(
    hass: HomeAssistant,
    mock_paperless_client: MagicMock,
    existing_url: str,
) -> None:
    """Test a host matches an entry with the host and https or http."""
    MockConfigEntry(
        domain=DOMAIN, data={**USER_INPUT_ONE, CONF_URL: existing_url}
    ).add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {**USER_INPUT_ONE, CONF_URL: "paperless.example.com"},
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    mock_paperless_client.assert_not_called()


@pytest.mark.usefixtures("mock_setup_entry")
async def test_reconfigure_flow_host(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_paperless: AsyncMock,
) -> None:
    """Test reconfiguring with a host saves the URL that reaches the server."""
    mock_config_entry.add_to_hass(hass)
    mock_paperless.initialize.side_effect = [PaperlessConnectionError(), None]

    result = await mock_config_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {**USER_INPUT_TWO, CONF_URL: "paperless.example.de"},
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert mock_config_entry.data == {
        **USER_INPUT_TWO,
        CONF_URL: "http://paperless.example.de",
    }
