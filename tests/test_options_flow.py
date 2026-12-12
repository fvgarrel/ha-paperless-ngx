"""Tests for the options flow of the Paperless-ngx integration."""

from unittest.mock import AsyncMock

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.paperless_ngx.aiopaperless import (
    PaperlessConnectionError,
    PaperlessError,
    PaperlessForbiddenError,
    PaperlessResponseError,
)
from custom_components.paperless_ngx.const import CONF_DUE_DATE_FIELD_ID, DOMAIN
from homeassistant.config_entries import ConfigEntryState, ConfigFlowResult
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import issue_registry as ir

from . import setup_integration


def _choices(result: ConfigFlowResult) -> tuple[list[dict[str, str]], str]:
    """Return the options and the default of the due date field of a form."""
    schema = result["data_schema"].schema
    [key] = schema
    assert key == CONF_DUE_DATE_FIELD_ID
    config = schema[key].config
    assert config["translation_key"] == CONF_DUE_DATE_FIELD_ID
    return config["options"], key.default()


async def test_select_due_date_field_id(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_paperless: AsyncMock,
) -> None:
    """Only date fields can be selected, and selecting one reloads the entry."""
    await setup_integration(hass, mock_config_entry)

    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"
    assert _choices(result) == (
        [
            {"value": "none", "label": "none"},
            {"value": "1", "label": "Due date"},
            {"value": "3", "label": "Paid on"},
        ],
        "none",
    )
    mock_paperless.custom_fields.to_list.assert_called_once_with()

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_DUE_DATE_FIELD_ID: "1"}
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_config_entry.options == {CONF_DUE_DATE_FIELD_ID: 1}
    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert mock_config_entry.runtime_data.due_date_field_id == 1


@pytest.mark.parametrize("mock_options", [{CONF_DUE_DATE_FIELD_ID: 3}])
async def test_select_no_field(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
) -> None:
    """The selected field is the default, and no field can be selected."""
    await setup_integration(hass, mock_config_entry)

    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    assert _choices(result)[1] == "3"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_DUE_DATE_FIELD_ID: "none"}
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_config_entry.options == {}
    assert mock_config_entry.runtime_data.due_date_field_id is None


@pytest.mark.parametrize("mock_options", [{CONF_DUE_DATE_FIELD_ID: 2}])
async def test_selected_field_no_longer_available(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
) -> None:
    """A selected field that is no date field anymore is not the default."""
    await setup_integration(hass, mock_config_entry)

    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)

    assert _choices(result)[1] == "none"


@pytest.mark.parametrize("mock_options", [{CONF_DUE_DATE_FIELD_ID: 9}])
@pytest.mark.parametrize("selection", ["none", "3"])
async def test_selection_resolves_issue(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    issue_registry: ir.IssueRegistry,
    selection: str,
) -> None:
    """Selecting another field or no field resolves the missing field issue."""
    await setup_integration(hass, mock_config_entry)
    issue_id = f"due_date_field_missing_{mock_config_entry.entry_id}"
    assert issue_registry.async_get_issue(DOMAIN, issue_id) is not None

    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_DUE_DATE_FIELD_ID: selection}
    )
    await hass.async_block_till_done()

    assert issue_registry.async_get_issue(DOMAIN, issue_id) is None


@pytest.mark.parametrize(
    ("side_effect", "reason"),
    [
        (PaperlessForbiddenError(), "custom_fields_forbidden"),
        (PaperlessConnectionError(), "cannot_connect"),
        (PaperlessResponseError(), "unknown"),
    ],
)
async def test_fields_unavailable(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_paperless: AsyncMock,
    side_effect: PaperlessError,
    reason: str,
) -> None:
    """The flow aborts if the custom fields cannot be listed."""
    await setup_integration(hass, mock_config_entry)
    mock_paperless.custom_fields.to_list.side_effect = side_effect

    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == reason


async def test_entry_not_loaded(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_paperless: AsyncMock,
) -> None:
    """The options cannot be changed while the entry is not loaded."""
    mock_paperless.initialize.side_effect = PaperlessConnectionError
    await setup_integration(hass, mock_config_entry)
    assert mock_config_entry.state is ConfigEntryState.SETUP_RETRY

    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "entry_not_loaded"
    mock_paperless.custom_fields.to_list.assert_not_called()
