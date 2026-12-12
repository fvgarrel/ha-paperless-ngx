"""The Paperless-ngx integration."""

from homeassistant.const import CONF_API_KEY, CONF_URL, CONF_VERIFY_SSL, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    ConfigEntryError,
    ConfigEntryNotReady,
)
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .aiopaperless import (
    PaperlessAuthenticationError,
    PaperlessClient,
    PaperlessConnectionError,
    PaperlessError,
    PaperlessForbiddenError,
    PaperlessInactiveUserError,
    PaperlessUnsupportedVersionError,
)
from .const import DOMAIN, LOGGER
from .coordinator import (
    PaperlessAsnCoordinator,
    PaperlessConfigEntry,
    PaperlessData,
    PaperlessInboxCoordinator,
    PaperlessStatisticCoordinator,
    PaperlessStatusCoordinator,
)

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.TODO, Platform.UPDATE]


async def async_setup_entry(hass: HomeAssistant, entry: PaperlessConfigEntry) -> None:
    """Set up Paperless-ngx from a config entry."""

    api = await _get_paperless_api(hass, entry)

    statistics_coordinator = PaperlessStatisticCoordinator(hass, entry, api)
    status_coordinator = PaperlessStatusCoordinator(hass, entry, api)
    next_asn_coordinator = PaperlessAsnCoordinator(hass, entry, api)
    inbox_coordinator = PaperlessInboxCoordinator(hass, entry, api)

    await statistics_coordinator.async_config_entry_first_refresh()

    try:
        await status_coordinator.async_config_entry_first_refresh()
    except ConfigEntryNotReady as err:
        # Catch the error so the integration doesn't fail
        # just because status coordinator fails.
        LOGGER.warning("Could not initialize status coordinator: %s", err)

    try:
        await next_asn_coordinator.async_config_entry_first_refresh()
    except ConfigEntryNotReady as err:
        LOGGER.warning("Could not initialize next ASN coordinator: %s", err)

    try:
        await inbox_coordinator.async_config_entry_first_refresh()
    except ConfigEntryNotReady as err:
        # The user may lack the permission to view documents.
        LOGGER.warning("Could not initialize inbox coordinator: %s", err)

    entry.runtime_data = PaperlessData(
        status=status_coordinator,
        statistics=statistics_coordinator,
        next_asn=next_asn_coordinator,
        inbox=inbox_coordinator,
    )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)


async def async_unload_entry(hass: HomeAssistant, entry: PaperlessConfigEntry) -> None:
    """Unload paperless-ngx config entry."""
    await hass.config_entries.async_unload_platforms_or_raise(entry, PLATFORMS)


async def _get_paperless_api(
    hass: HomeAssistant,
    entry: PaperlessConfigEntry,
) -> PaperlessClient:
    """Create and initialize paperless-ngx API."""

    try:
        api = PaperlessClient(
            entry.data[CONF_URL],
            entry.data[CONF_API_KEY],
            session=async_get_clientsession(
                hass, entry.data.get(CONF_VERIFY_SSL, True)
            ),
        )
    except ValueError as err:
        # The stored URL is not an absolute http or https URL.
        raise ConfigEntryError(
            translation_domain=DOMAIN,
            translation_key="cannot_connect",
        ) from err

    try:
        await api.initialize()
    except PaperlessConnectionError as err:
        raise ConfigEntryNotReady(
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
        raise ConfigEntryError(
            translation_domain=DOMAIN,
            translation_key="forbidden",
        ) from err
    except PaperlessUnsupportedVersionError as err:
        raise ConfigEntryError(
            translation_domain=DOMAIN,
            translation_key="unsupported_version",
        ) from err
    except PaperlessError as err:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN,
            translation_key="cannot_connect",
        ) from err
    else:
        return api
