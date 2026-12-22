"""Adds a dock that was found by Bluetooth."""

from typing import Any

import probatio

from homeassistant.components import bluetooth
from homeassistant.components.bluetooth import BluetoothServiceInfoBleak
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_ADDRESS

from .const import DOMAIN, LOCAL_NAME, MANUFACTURER, MODEL


def _title(address: str) -> str:
    return f"{MANUFACTURER} {MODEL} ({address[-5:]})"


class LiviaUkkoConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the config flow."""

    VERSION = 1

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """Handle a dock that was discovered."""
        await self.async_set_unique_id(discovery_info.address)
        self._abort_if_unique_id_configured()
        self.context["title_placeholders"] = {"name": _title(discovery_info.address)}
        return await self.async_step_confirm()

    async def async_step_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask whether to add the discovered dock."""
        assert self.unique_id is not None
        if user_input is not None:
            return self._create_entry(self.unique_id)
        self._set_confirm_only()
        return self.async_show_form(
            step_id="confirm",
            description_placeholders={"name": _title(self.unique_id)},
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Let the user select one of the docks in range."""
        if user_input is not None:
            address = user_input[CONF_ADDRESS]
            await self.async_set_unique_id(address, raise_on_progress=False)
            self._abort_if_unique_id_configured()
            return self._create_entry(address)

        await bluetooth.async_request_active_scan(self.hass)
        configured = self._async_current_ids(include_ignore=False)
        addresses = {
            info.address: _title(info.address)
            for info in bluetooth.async_discovered_service_info(
                self.hass, connectable=True
            )
            if info.name == LOCAL_NAME and info.address not in configured
        }
        if not addresses:
            return self.async_abort(reason="no_devices_found")
        return self.async_show_form(
            step_id="user",
            data_schema=probatio.Schema(
                {probatio.Required(CONF_ADDRESS): probatio.In(addresses)}
            ),
        )

    def _create_entry(self, address: str) -> ConfigFlowResult:
        return self.async_create_entry(
            title=_title(address), data={CONF_ADDRESS: address}
        )
