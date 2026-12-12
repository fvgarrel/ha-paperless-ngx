"""The Paperless-ngx integration."""

from homeassistant.const import CONF_API_KEY, CONF_URL, CONF_VERIFY_SSL, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    ConfigEntryError,
    ConfigEntryNotReady,
)
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .aiopaperless import (
    CustomFieldDataType,
    PaperlessAuthenticationError,
    PaperlessClient,
    PaperlessConnectionError,
    PaperlessError,
    PaperlessForbiddenError,
    PaperlessInactiveUserError,
    PaperlessUnsupportedVersionError,
)
from .const import CONF_DUE_DATE_FIELD_ID, DOMAIN, ISSUE_DUE_DATE_FIELD_MISSING, LOGGER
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
        due_date_field_id=await _async_due_date_field_id(hass, entry, api),
    )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)


async def async_unload_entry(hass: HomeAssistant, entry: PaperlessConfigEntry) -> None:
    """Unload paperless-ngx config entry."""
    await hass.config_entries.async_unload_platforms_or_raise(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: PaperlessConfigEntry) -> None:
    """Remove the repair issue of a removed config entry."""
    ir.async_delete_issue(hass, DOMAIN, _due_date_issue_id(entry))


def _due_date_issue_id(entry: PaperlessConfigEntry) -> str:
    """Return the ID of the repair issue about a missing due date field."""
    return f"{ISSUE_DUE_DATE_FIELD_MISSING}_{entry.entry_id}"


async def _async_due_date_field_id(
    hass: HomeAssistant, entry: PaperlessConfigEntry, api: PaperlessClient
) -> int | None:
    """Return the ID of the selected due date field if it is still a date field.

    A deleted field is reported in a repair issue, and the to-do list shows
    no due dates until another field is selected. If the field cannot be
    checked, it is kept: the documents still carry its values.
    """
    issue_id = _due_date_issue_id(entry)
    if (field_id := entry.options.get(CONF_DUE_DATE_FIELD_ID)) is None:
        ir.async_delete_issue(hass, DOMAIN, issue_id)
        return None
    try:
        fields = await api.custom_fields.where(lambda f: f.id == field_id).to_list()
    except PaperlessError as err:
        # For example without the permission to view custom fields. An issue
        # from an earlier setup is kept, since the field may still be gone.
        LOGGER.debug("Could not check the due date field %s: %s", field_id, err)
        return int(field_id)
    if any(
        field.id == field_id and field.data_type is CustomFieldDataType.DATE
        for field in fields
    ):
        ir.async_delete_issue(hass, DOMAIN, issue_id)
        return int(field_id)
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id,
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key=ISSUE_DUE_DATE_FIELD_MISSING,
        translation_placeholders={"title": entry.title},
    )
    return None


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
