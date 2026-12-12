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
    # Titles and names of documents are personal data, so only counts are
    # included.
    inbox = entry.runtime_data.inbox.data_or_none
    return {
        "pngx_version": entry.runtime_data.status.api.server_version,
        # The options hold only the ID of the due date field, no names.
        "options": dict(entry.options),
        "due_date_field": entry.runtime_data.due_date_field,
        "data": {
            "statistics": statistics.to_dict(),
            "status": status.to_dict() if status is not None else None,
            "inbox": (
                {
                    "documents": len(inbox.documents),
                    "read_only_documents": sum(
                        document.user_can_change is False
                        for document in inbox.documents
                    ),
                    "documents_with_custom_fields": sum(
                        bool(document.custom_fields) for document in inbox.documents
                    ),
                }
                if inbox is not None
                else None
            ),
        },
    }
