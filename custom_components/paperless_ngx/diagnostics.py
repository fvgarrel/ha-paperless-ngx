"""Diagnostics support for Paperless-ngx."""

from typing import Any

from homeassistant.core import HomeAssistant

from .coordinator import PaperlessConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,
    entry: PaperlessConfigEntry,
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    statistics = entry.runtime_data.statistics.data
    # The status coordinator has no data if its first refresh failed,
    # e.g. because the user lacks the system status permission.
    status = entry.runtime_data.status.data
    return {
        "pngx_version": entry.runtime_data.status.api.server_version,
        "data": {
            "statistics": statistics.to_dict(),
            "status": status.to_dict() if status is not None else None,
        },
    }
