"""Config flow for Amber Electric Usage."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_API_TOKEN
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    EntitySelector,
    EntitySelectorConfig,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import AmberApiClient, AmberApiError, AmberAuthError
from .const import (
    API_TOKEN_URL,
    CONF_LOCAL_ENERGY,
    CONF_NMI,
    CONF_PRICE,
    CONF_SITE_ID,
    DOMAIN,
)

TOKEN_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_API_TOKEN): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD)
        )
    }
)


class AmberUsageConfigFlow(ConfigFlow, domain=DOMAIN):
    """Ask for an Amber API token and the site to read."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialise the flow."""
        self._token: str | None = None
        self._sites: list[dict[str, Any]] = []

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> AmberUsageOptionsFlow:
        """Return the options flow."""
        return AmberUsageOptionsFlow()

    async def _async_sites(self, token: str, errors: dict[str, str]) -> list[dict[str, Any]]:
        """Return the open sites for a token, recording why if there are none."""
        client = AmberApiClient(async_get_clientsession(self.hass), token)
        try:
            sites = await client.async_get_sites()
        except AmberAuthError:
            errors[CONF_API_TOKEN] = "invalid_api_token"
            return []
        except AmberApiError:
            errors["base"] = "cannot_connect"
            return []
        sites = [site for site in sites if site.get("status") != "closed"]
        if not sites:
            errors[CONF_API_TOKEN] = "no_site"
        return sites

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the API token."""
        errors: dict[str, str] = {}
        if user_input is not None:
            token = user_input[CONF_API_TOKEN].strip()
            sites = await self._async_sites(token, errors)
            if sites:
                self._token = token
                self._sites = sites
                if len(sites) == 1:
                    return await self._async_create(sites[0])
                return await self.async_step_site()

        return self.async_show_form(
            step_id="user",
            data_schema=TOKEN_SCHEMA,
            description_placeholders={"api_url": API_TOKEN_URL},
            errors=errors,
        )

    async def async_step_site(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask which site to read when the token covers several."""
        if user_input is not None:
            site = next(s for s in self._sites if s["id"] == user_input[CONF_SITE_ID])
            return await self._async_create(site)

        return self.async_show_form(
            step_id="site",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_SITE_ID): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                SelectOptionDict(
                                    value=site["id"], label=str(site.get("nmi", site["id"]))
                                )
                                for site in self._sites
                            ],
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    )
                }
            ),
        )

    async def _async_create(self, site: dict[str, Any]) -> ConfigFlowResult:
        await self.async_set_unique_id(site["id"])
        self._abort_if_unique_id_configured()
        nmi = str(site.get("nmi", site["id"]))
        return self.async_create_entry(
            title=f"Amber usage {nmi}",
            data={
                CONF_API_TOKEN: self._token,
                CONF_SITE_ID: site["id"],
                CONF_NMI: nmi,
            },
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Start again when Amber rejects the stored token."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a replacement API token."""
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        if user_input is not None:
            token = user_input[CONF_API_TOKEN].strip()
            sites = await self._async_sites(token, errors)
            if sites and not any(s["id"] == entry.data[CONF_SITE_ID] for s in sites):
                errors[CONF_API_TOKEN] = "wrong_site"
            elif sites:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_API_TOKEN: token}
                )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=TOKEN_SCHEMA,
            description_placeholders={"api_url": API_TOKEN_URL},
            errors=errors,
        )


class AmberUsageOptionsFlow(OptionsFlow):
    """Choose a local meter and price sensor for estimating unpublished hours."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the two sensors; leaving both empty turns estimates off."""
        errors: dict[str, str] = {}
        if user_input is not None:
            chosen = {
                key: user_input[key]
                for key in (CONF_LOCAL_ENERGY, CONF_PRICE)
                if user_input.get(key)
            }
            if len(chosen) == 1:
                errors["base"] = "both_or_neither"
            else:
                return self.async_create_entry(data=chosen)

        current = user_input if user_input is not None else self.config_entry.options
        schema = vol.Schema(
            {
                vol.Optional(CONF_LOCAL_ENERGY): EntitySelector(
                    EntitySelectorConfig(domain="sensor", device_class="energy")
                ),
                vol.Optional(CONF_PRICE): EntitySelector(
                    EntitySelectorConfig(domain="sensor")
                ),
            }
        )
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(schema, current),
            errors=errors,
        )
