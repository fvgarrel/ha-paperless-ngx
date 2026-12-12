"""Tests for Paperless-ngx sensor platform."""

from unittest.mock import AsyncMock

from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.components.diagnostics import get_diagnostics_for_config_entry
from pytest_homeassistant.typing import ClientSessionGenerator
from syrupy.assertion import SnapshotAssertion

from custom_components.paperless_ngx.aiopaperless import PaperlessForbiddenError
from homeassistant.core import HomeAssistant

from . import setup_integration


async def test_config_entry_diagnostics(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    mock_paperless: AsyncMock,
    mock_config_entry: MockConfigEntry,
    snapshot: SnapshotAssertion,
) -> None:
    """Test generating diagnostics for a device entry."""
    await setup_integration(hass, mock_config_entry)
    assert (
        await get_diagnostics_for_config_entry(hass, hass_client, mock_config_entry)
        == snapshot
    )


async def test_config_entry_diagnostics_without_status(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    mock_paperless: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test diagnostics when the user may not read the system status."""
    mock_paperless.system_status.side_effect = PaperlessForbiddenError
    await setup_integration(hass, mock_config_entry)

    diagnostics = await get_diagnostics_for_config_entry(
        hass, hass_client, mock_config_entry
    )

    assert diagnostics["data"]["status"] is None
    assert diagnostics["data"]["statistics"]["documents_total"] == 999


async def test_config_entry_diagnostics_without_inbox(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    mock_paperless: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test diagnostics when the user may not view documents."""
    mock_paperless.documents.to_list.side_effect = PaperlessForbiddenError
    await setup_integration(hass, mock_config_entry)

    diagnostics = await get_diagnostics_for_config_entry(
        hass, hass_client, mock_config_entry
    )

    assert diagnostics["data"]["inbox"] is None
