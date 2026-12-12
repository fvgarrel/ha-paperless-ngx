"""Config flow for the Paperless-ngx integration."""

from collections.abc import Mapping
from typing import Any, override

import probatio

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_API_KEY, CONF_URL, CONF_VERIFY_SSL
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

STEP_USER_DATA_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_URL): str,
        probatio.Required(probatio.Secret(CONF_API_KEY)): str,
        probatio.Required(CONF_VERIFY_SSL, default=True): bool,
    }
)


class PaperlessConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Paperless-ngx."""

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step."""

        errors: dict[str, str] = {}
        if user_input is not None:
            self._async_abort_entries_match(
                {
                    CONF_URL: user_input[CONF_URL],
                    CONF_API_KEY: user_input[CONF_API_KEY],
                }
            )

            client, errors = await self._validate_input(user_input)

            if client is not None:
                return self.async_create_entry(
                    title=await _async_entry_title(client), data=user_input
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
            self._async_abort_entries_match(
                {
                    CONF_URL: user_input[CONF_URL],
                    CONF_API_KEY: user_input[CONF_API_KEY],
                }
            )

            _, errors = await self._validate_input(user_input)

            if not errors:
                return self.async_update_reload_and_abort(entry, data=user_input)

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

            _, errors = await self._validate_input(updated_data)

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

    async def _validate_input(
        self, user_input: dict[str, Any]
    ) -> tuple[PaperlessClient | None, dict[str, str]]:
        """Connect to Paperless-ngx with the user input.

        Return the initialized client, or None and the errors to show.
        """
        errors: dict[str, str] = {}

        try:
            client = PaperlessClient(
                user_input[CONF_URL],
                user_input[CONF_API_KEY],
                session=async_get_clientsession(
                    self.hass, user_input.get(CONF_VERIFY_SSL, True)
                ),
            )
            await client.initialize()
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
            return client, {}

        return None, errors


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
