"""Diagnostics support for Paperless-ngx."""

from typing import Any

from homeassistant.core import HomeAssistant

from .coordinator import PaperlessConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,
    entry: PaperlessConfigEntry,
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    return {
        "pngx_version": entry.runtime_data.status.api.server_version,
        "data": {
            "statistics": entry.runtime_data.statistics.data.to_dict(),
            "status": entry.runtime_data.status.data.to_dict(),
        },
    }
