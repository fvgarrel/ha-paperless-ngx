"""Test the Paperless-ngx integration initialization."""

from unittest.mock import AsyncMock

import pytest
from pytest_homeassistant.common import MockConfigEntry, patch

from custom_components.paperless_ngx.aiopaperless import (
    CustomField,
    CustomFieldDataType,
    NamedObjectFields,
    PaperlessConnectionError,
    PaperlessForbiddenError,
    PaperlessInactiveUserError,
    PaperlessInvalidTokenError,
    PaperlessResponseError,
    PaperlessUnsupportedVersionError,
)
from custom_components.paperless_ngx.const import CONF_DUE_DATE_FIELD_ID, DOMAIN
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from . import setup_integration
from .conftest import query_params


async def test_load_unload_config_entry(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test loading and unloading the integration."""
    await setup_integration(hass, mock_config_entry)

    assert mock_config_entry.state is ConfigEntryState.LOADED

    await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert mock_config_entry.state is ConfigEntryState.NOT_LOADED


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_load_config_entry_next_asn_unavailable(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_paperless: AsyncMock,
) -> None:
    """Test integration setup succeeds when the initial ASN request fails."""
    mock_paperless.documents.next_asn.side_effect = PaperlessResponseError

    await setup_integration(hass, mock_config_entry)

    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert (
        hass.states.get("sensor.paperless_ngx_next_archive_serial_number").state
        == STATE_UNAVAILABLE
    )


async def test_load_config_status_forbidden(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_paperless: AsyncMock,
) -> None:
    """Test loading and unloading the integration."""
    mock_paperless.system_status.side_effect = PaperlessForbiddenError

    await setup_integration(hass, mock_config_entry)

    assert mock_config_entry.state is ConfigEntryState.LOADED

    await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert mock_config_entry.state is ConfigEntryState.NOT_LOADED


@pytest.mark.parametrize(
    ("side_effect", "expected_state", "expected_error_key"),
    [
        (PaperlessConnectionError(), ConfigEntryState.SETUP_RETRY, "cannot_connect"),
        (PaperlessInvalidTokenError(), ConfigEntryState.SETUP_ERROR, "invalid_api_key"),
        (
            PaperlessInactiveUserError(),
            ConfigEntryState.SETUP_ERROR,
            "user_inactive_or_deleted",
        ),
        (PaperlessForbiddenError(), ConfigEntryState.SETUP_ERROR, "forbidden"),
        (
            PaperlessUnsupportedVersionError(),
            ConfigEntryState.SETUP_ERROR,
            "unsupported_version",
        ),
        (PaperlessResponseError(), ConfigEntryState.SETUP_RETRY, "cannot_connect"),
    ],
)
async def test_setup_config_error_handling(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_paperless: AsyncMock,
    side_effect: Exception,
    expected_state: ConfigEntryState,
    expected_error_key: str,
) -> None:
    """Test all initialization error paths during setup."""
    mock_paperless.initialize.side_effect = side_effect

    await setup_integration(hass, mock_config_entry)

    assert mock_config_entry.state is expected_state
    assert mock_config_entry.error_reason_translation_key == expected_error_key


async def test_setup_invalid_url(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Test setup fails permanently for a URL the client rejects."""
    with patch(
        "custom_components.paperless_ngx.PaperlessClient",
        side_effect=ValueError("Not an absolute http or https URL"),
    ):
        await setup_integration(hass, mock_config_entry)

    assert mock_config_entry.state is ConfigEntryState.SETUP_ERROR
    assert mock_config_entry.error_reason_translation_key == "cannot_connect"


ISSUE_ID = "due_date_field_missing_0KLG00V55WEVTJ0CJHM0GADNGH"


@pytest.mark.parametrize("mock_options", [{CONF_DUE_DATE_FIELD_ID: 1}])
async def test_due_date_field_id(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_paperless: AsyncMock,
    issue_registry: ir.IssueRegistry,
) -> None:
    """A selected date field that exists is used and raises no issue."""
    await setup_integration(hass, mock_config_entry)

    assert mock_config_entry.runtime_data.due_date_field_id == 1
    mock_paperless.custom_fields.to_list.assert_called_once_with()
    assert query_params(mock_paperless.custom_fields, NamedObjectFields()) == {
        "id": "1"
    }
    assert issue_registry.async_get_issue(DOMAIN, ISSUE_ID) is None


@pytest.mark.parametrize("mock_options", [{CONF_DUE_DATE_FIELD_ID: 1}])
@pytest.mark.parametrize(
    "fields",
    [
        [],
        [CustomField(id=1, name="Due date", data_type=CustomFieldDataType.STRING)],
    ],
    ids=["deleted", "no_date_field"],
)
async def test_due_date_field_missing(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_paperless: AsyncMock,
    issue_registry: ir.IssueRegistry,
    fields: list[CustomField],
) -> None:
    """A missing field raises a repair issue that goes away with a new field."""
    mock_paperless.custom_fields.to_list.return_value = fields

    await setup_integration(hass, mock_config_entry)

    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert mock_config_entry.runtime_data.due_date_field_id is None
    issue = issue_registry.async_get_issue(DOMAIN, ISSUE_ID)
    assert issue is not None
    assert issue.translation_key == "due_date_field_missing"
    assert issue.translation_placeholders == {"title": "Paperless-ngx"}
    assert not issue.is_fixable

    # Another field is selected in the options, which reloads the entry.
    mock_paperless.custom_fields.to_list.return_value = [
        CustomField(id=3, name="Paid on", data_type=CustomFieldDataType.DATE)
    ]
    hass.config_entries.async_update_entry(
        mock_config_entry, options={CONF_DUE_DATE_FIELD_ID: 3}
    )
    await hass.config_entries.async_reload(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert mock_config_entry.runtime_data.due_date_field_id == 3
    assert issue_registry.async_get_issue(DOMAIN, ISSUE_ID) is None


@pytest.mark.parametrize("mock_options", [{CONF_DUE_DATE_FIELD_ID: 1}])
async def test_due_date_field_id_issue_removed_without_field(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_paperless: AsyncMock,
    issue_registry: ir.IssueRegistry,
) -> None:
    """Selecting no field removes the issue about a missing field."""
    mock_paperless.custom_fields.to_list.return_value = []
    await setup_integration(hass, mock_config_entry)
    assert issue_registry.async_get_issue(DOMAIN, ISSUE_ID) is not None

    hass.config_entries.async_update_entry(mock_config_entry, options={})
    await hass.config_entries.async_reload(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert issue_registry.async_get_issue(DOMAIN, ISSUE_ID) is None


@pytest.mark.parametrize("mock_options", [{CONF_DUE_DATE_FIELD_ID: 1}])
async def test_due_date_field_id_not_checked(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_paperless: AsyncMock,
    issue_registry: ir.IssueRegistry,
) -> None:
    """A field that cannot be checked is kept, as documents carry its values."""
    mock_paperless.custom_fields.to_list.side_effect = PaperlessForbiddenError

    await setup_integration(hass, mock_config_entry)

    assert mock_config_entry.runtime_data.due_date_field_id == 1
    assert issue_registry.async_get_issue(DOMAIN, ISSUE_ID) is None


@pytest.mark.parametrize("mock_options", [{CONF_DUE_DATE_FIELD_ID: 1}])
async def test_remove_entry_removes_issue(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_paperless: AsyncMock,
    issue_registry: ir.IssueRegistry,
) -> None:
    """Removing the entry removes its repair issue."""
    mock_paperless.custom_fields.to_list.return_value = []
    await setup_integration(hass, mock_config_entry)
    assert issue_registry.async_get_issue(DOMAIN, ISSUE_ID) is not None

    await hass.config_entries.async_remove(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert issue_registry.async_get_issue(DOMAIN, ISSUE_ID) is None
