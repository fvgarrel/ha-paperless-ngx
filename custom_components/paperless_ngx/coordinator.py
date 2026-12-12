"""Paperless-ngx Status coordinator."""

from abc import abstractmethod
import asyncio
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import timedelta
from typing import override

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .aiopaperless import (
    Document,
    NamedObjectsResource,
    PaperlessAuthenticationError,
    PaperlessClient,
    PaperlessConnectionError,
    PaperlessError,
    PaperlessForbiddenError,
    PaperlessInactiveUserError,
    PaperlessModel,
    Statistics,
    SystemStatus,
)
from .const import DOMAIN, LOGGER

type PaperlessConfigEntry = ConfigEntry[PaperlessData]

UPDATE_INTERVAL_INBOX = timedelta(seconds=60)
UPDATE_INTERVAL_NEXT_ASN = timedelta(seconds=60)
UPDATE_INTERVAL_STATISTICS = timedelta(seconds=120)
UPDATE_INTERVAL_STATUS = timedelta(seconds=300)


@dataclass
class PaperlessData:
    """Data for the Paperless-ngx integration."""

    statistics: PaperlessStatisticCoordinator
    status: PaperlessStatusCoordinator
    next_asn: PaperlessAsnCoordinator
    inbox: PaperlessInboxCoordinator


@dataclass(frozen=True, kw_only=True)
class InboxData:
    """Documents in the inbox, newest first, and the names they refer to.

    The name mappings only hold the objects the user may see.
    """

    documents: list[Document]
    tag_names: dict[int, str]
    inbox_tags: set[int]
    correspondent_names: dict[int, str]
    document_type_names: dict[int, str]


class PaperlessCoordinator[DataT](DataUpdateCoordinator[DataT]):
    """Coordinator to manage fetching Paperless-ngx API."""

    config_entry: PaperlessConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: PaperlessConfigEntry,
        api: PaperlessClient,
        name: str,
        update_interval: timedelta,
    ) -> None:
        """Initialize Paperless-ngx statistics coordinator."""
        self.api = api

        super().__init__(
            hass,
            LOGGER,
            config_entry=entry,
            name=name,
            update_interval=update_interval,
        )

    @override
    async def _async_update_data(self) -> DataT:
        """Update data via internal method."""
        try:
            return await self._async_update_data_internal()
        except PaperlessConnectionError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="cannot_connect",
            ) from err
        except PaperlessInactiveUserError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN,
                translation_key="user_inactive_or_deleted",
            ) from err
        except PaperlessAuthenticationError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN,
                translation_key="invalid_api_key",
            ) from err
        except PaperlessForbiddenError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="forbidden",
            ) from err
        except PaperlessError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="unknown",
            ) from err

    @abstractmethod
    async def _async_update_data_internal(self) -> DataT:
        """Update data via paperless-ngx API."""


class PaperlessStatisticCoordinator(PaperlessCoordinator[Statistics]):
    """Coordinator to manage Paperless-ngx statistic updates."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: PaperlessConfigEntry,
        api: PaperlessClient,
    ) -> None:
        """Initialize Paperless-ngx status coordinator."""
        super().__init__(
            hass,
            entry,
            api,
            name="Statistics Coordinator",
            update_interval=UPDATE_INTERVAL_STATISTICS,
        )

    @override
    async def _async_update_data_internal(self) -> Statistics:
        """Fetch statistics data from API endpoint."""
        return await self.api.statistics()


class PaperlessStatusCoordinator(PaperlessCoordinator[SystemStatus]):
    """Coordinator to manage Paperless-ngx status updates."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: PaperlessConfigEntry,
        api: PaperlessClient,
    ) -> None:
        """Initialize Paperless-ngx status coordinator."""
        super().__init__(
            hass,
            entry,
            api,
            name="Status Coordinator",
            update_interval=UPDATE_INTERVAL_STATUS,
        )

    @override
    async def _async_update_data_internal(self) -> SystemStatus:
        """Fetch status data from API endpoint."""
        return await self.api.system_status()


class PaperlessAsnCoordinator(PaperlessCoordinator[int]):
    """Coordinator to manage the next archive serial number update."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: PaperlessConfigEntry,
        api: PaperlessClient,
    ) -> None:
        """Initialize Paperless-ngx ASN coordinator."""
        super().__init__(
            hass,
            entry,
            api,
            name="Next ASN Coordinator",
            update_interval=UPDATE_INTERVAL_NEXT_ASN,
        )

    @override
    async def _async_update_data_internal(self) -> int:
        """Fetch the next archive serial number from the API."""
        return await self.api.documents.next_asn()


class PaperlessInboxCoordinator(PaperlessCoordinator[InboxData]):
    """Coordinator to manage the documents in the inbox."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: PaperlessConfigEntry,
        api: PaperlessClient,
    ) -> None:
        """Initialize Paperless-ngx inbox coordinator."""
        super().__init__(
            hass,
            entry,
            api,
            name="Inbox Coordinator",
            update_interval=UPDATE_INTERVAL_INBOX,
        )

    @override
    async def _async_update_data_internal(self) -> InboxData:
        """Fetch the documents in the inbox and the names of their objects."""
        documents = await self.api.documents.list(
            is_in_inbox=True, ordering=("-added", "-id")
        )
        tags, correspondents, document_types = await asyncio.gather(
            _visible_objects(
                self.api.tags, (tag for doc in documents for tag in doc.tags)
            ),
            _visible_objects(
                self.api.correspondents, (doc.correspondent for doc in documents)
            ),
            _visible_objects(
                self.api.document_types, (doc.document_type for doc in documents)
            ),
        )
        return InboxData(
            documents=documents,
            tag_names={tag.id: tag.name for tag in tags},
            inbox_tags={tag.id for tag in tags if tag.is_inbox_tag},
            correspondent_names={item.id: item.name for item in correspondents},
            document_type_names={item.id: item.name for item in document_types},
        )


async def _visible_objects[ModelT: PaperlessModel](
    resource: NamedObjectsResource[ModelT], ids: Iterable[int | None]
) -> list[ModelT]:
    """Return the objects with the given IDs that the user may see.

    A user may see documents without the permission to view tags,
    correspondents or document types; the names are left out then.
    """
    try:
        return await resource.list(item for item in ids if item is not None)
    except PaperlessForbiddenError:
        return []
