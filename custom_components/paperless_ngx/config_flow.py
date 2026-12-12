"""Config flow for the Paperless-ngx integration."""

from collections.abc import Mapping
import contextlib
import ipaddress
import re
from typing import Any, override

import aiohttp
import probatio

from homeassistant.config_entries import (
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_API_KEY, CONF_URL, CONF_VERIFY_SSL
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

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
from .const import CONF_DUE_DATE_FIELD_ID, DOMAIN, LOGGER
from .coordinator import PaperlessConfigEntry

STEP_USER_DATA_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_URL): str,
        probatio.Required(probatio.Secret(CONF_API_KEY)): str,
        probatio.Required(CONF_VERIFY_SSL, default=True): bool,
    }
)

# Value of the due date field option that selects no field.
NO_FIELD = "none"

# The start of a URL with a scheme, such as "https://".
_SCHEME_PREFIX = re.compile(r"[a-z][a-z0-9+.-]*://", re.IGNORECASE)


class PaperlessConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Paperless-ngx."""

    @staticmethod
    @callback
    @override
    def async_get_options_flow(
        config_entry: PaperlessConfigEntry,
    ) -> PaperlessOptionsFlow:
        """Create the options flow."""
        return PaperlessOptionsFlow()

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step."""

        errors: dict[str, str] = {}
        if user_input is not None:
            self._async_abort_if_configured(user_input)

            data, client, errors = await self._validate_input(user_input)

            if client is not None:
                return self.async_create_entry(
                    title=await _async_entry_title(client), data=data
                )

        return self.async_show_form(
            step_id="user", data_schema=STEP_USER_DATA_SCHEMA, errors=errors
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Reconfigure flow for Paperless-ngx integration."""

        entry = self._get_reconfigure_entry()

        errors: dict[str, str] = {}
        if user_input is not None:
            self._async_abort_if_configured(user_input)

            data, _, errors = await self._validate_input(user_input)

            if not errors:
                return self.async_update_reload_and_abort(entry, data=data)

        if user_input is not None:
            suggested_values = user_input
        else:
            suggested_values = {
                CONF_URL: entry.data[CONF_URL],
                CONF_VERIFY_SSL: entry.data.get(CONF_VERIFY_SSL, True),
            }

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                data_schema=STEP_USER_DATA_SCHEMA,
                suggested_values=suggested_values,
            ),
            errors=errors,
        )

    async def async_step_reauth(
        self, user_input: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Handle re-auth."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Reauth flow for Paperless-ngx integration."""

        entry = self._get_reauth_entry()

        errors: dict[str, str] = {}
        if user_input is not None:
            updated_data = {**entry.data, CONF_API_KEY: user_input[CONF_API_KEY]}

            _, _, errors = await self._validate_input(updated_data)

            if not errors:
                return self.async_update_reload_and_abort(
                    entry,
                    data=updated_data,
                )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=probatio.Schema(
                {probatio.Required(probatio.Secret(CONF_API_KEY)): str}
            ),
            errors=errors,
        )

    @callback
    def _async_abort_if_configured(self, user_input: Mapping[str, Any]) -> None:
        """Abort if an entry with the URL and API key of the input exists.

        For a host without a scheme, an entry with the host and either
        https or http matches.
        """
        for url in _candidate_urls(user_input[CONF_URL]):
            self._async_abort_entries_match(
                {CONF_URL: url, CONF_API_KEY: user_input[CONF_API_KEY]}
            )

    async def _validate_input(
        self, user_input: Mapping[str, Any]
    ) -> tuple[dict[str, Any], PaperlessClient | None, dict[str, str]]:
        """Connect to Paperless-ngx with the user input.

        Return the entry data, with the URL that reached the server, and the
        initialized client. If the connection fails, the client is None and
        the errors to show are returned.
        """
        errors: dict[str, str] = {}
        data = dict(user_input)

        try:
            data[CONF_URL], client = await _async_connect(
                _candidate_urls(user_input[CONF_URL]),
                user_input[CONF_API_KEY],
                async_get_clientsession(
                    self.hass, user_input.get(CONF_VERIFY_SSL, True)
                ),
            )
        except ValueError:
            # The URL is not an absolute http or https URL.
            errors[CONF_URL] = "cannot_connect"
        except PaperlessConnectionError:
            errors[CONF_URL] = "cannot_connect"
        except PaperlessInactiveUserError:
            errors[CONF_API_KEY] = "user_inactive_or_deleted"
        except PaperlessAuthenticationError:
            errors[CONF_API_KEY] = "invalid_api_key"
        except PaperlessForbiddenError:
            errors[CONF_API_KEY] = "forbidden"
        except PaperlessUnsupportedVersionError:
            errors[CONF_URL] = "unsupported_version"
        except PaperlessError:
            errors[CONF_URL] = "cannot_connect"
        except Exception as err:  # noqa: BLE001
            LOGGER.exception("Unexpected exception: %s", err)
            errors["base"] = "unknown"
        else:
            return data, client, {}

        return data, None, errors


class PaperlessOptionsFlow(OptionsFlowWithReload):
    """Handle the options of a Paperless-ngx entry."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Select the custom field with the due dates of documents."""
        entry: PaperlessConfigEntry = self.config_entry
        if entry.state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="entry_not_loaded")

        if user_input is not None:
            field = user_input[CONF_DUE_DATE_FIELD_ID]
            return self.async_create_entry(
                data={} if field == NO_FIELD else {CONF_DUE_DATE_FIELD_ID: int(field)}
            )

        try:
            fields = await entry.runtime_data.inbox.api.custom_fields.to_list()
        except PaperlessForbiddenError:
            return self.async_abort(reason="custom_fields_forbidden")
        except PaperlessConnectionError:
            return self.async_abort(reason="cannot_connect")
        except PaperlessError:
            return self.async_abort(reason="unknown")

        options = [SelectOptionDict(value=NO_FIELD, label=NO_FIELD)] + [
            SelectOptionDict(value=str(field.id), label=field.name)
            for field in fields
            if field.data_type is CustomFieldDataType.DATE
        ]
        selected = str(entry.options.get(CONF_DUE_DATE_FIELD_ID, NO_FIELD))
        if selected not in {option["value"] for option in options}:
            # The selected field was deleted or is no date field anymore.
            selected = NO_FIELD
        return self.async_show_form(
            step_id="init",
            data_schema=probatio.Schema(
                {
                    probatio.Required(
                        CONF_DUE_DATE_FIELD_ID, default=selected
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=options,
                            mode=SelectSelectorMode.DROPDOWN,
                            translation_key=CONF_DUE_DATE_FIELD_ID,
                        )
                    ),
                }
            ),
        )


def _candidate_urls(url: str) -> list[str]:
    """Return the URLs to try for the URL or host the user entered.

    A URL with a scheme is used as entered. A host or IP address, optionally
    with port and path, such as ``paperless.local:8000``, is tried with
    https first and then with http.
    """
    url = url.strip()
    if _SCHEME_PREFIX.match(url):
        return [url]
    with contextlib.suppress(ValueError):
        if ipaddress.ip_address(url).version == 6:
            # A URL has IPv6 addresses in brackets.
            url = f"[{url}]"
    return [f"https://{url}", f"http://{url}"]


async def _async_connect(
    urls: list[str], token: str, session: aiohttp.ClientSession
) -> tuple[str, PaperlessClient]:
    """Return the first URL that reaches the server and its initialized client.

    The next URL is tried only if the server cannot be reached at a URL,
    not if it answers with an error, such as for an invalid API key.
    Raises the error of the last URL.
    """
    for url in urls[:-1]:
        client = PaperlessClient(url, token, session=session)
        try:
            await client.initialize()
        except PaperlessConnectionError as err:
            LOGGER.debug("Cannot connect to %s, trying the next URL: %s", url, err)
        else:
            return url, client
    client = PaperlessClient(urls[-1], token, session=session)
    await client.initialize()
    return urls[-1], client


async def _async_entry_title(client: PaperlessClient) -> str:
    """Return the title of a new entry: the user and the host of the server.

    The user is the first name from the profile. Without one, it is the
    username, which needs the permission to view UI settings, and without
    that the title is only the host.
    """
    host = client.server_url.host_port_subcomponent or str(client.server_url)
    name = client.profile.first_name.strip() if client.profile else ""
    if not name:
        try:
            name = (await client.ui_settings()).user.username
        except PaperlessError as err:
            LOGGER.debug("Could not read the username for the entry title: %s", err)
    return f"{name} @ {host}" if name else host
