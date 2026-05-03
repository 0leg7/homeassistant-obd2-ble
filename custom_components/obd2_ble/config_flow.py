"""Config flow для OBD-II BLE."""
from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_discovered_service_info,
)
from homeassistant.config_entries import ConfigEntry, ConfigFlow, OptionsFlow
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .const import (
    CONF_ADDRESS,
    CONF_INTERVAL,
    CONF_NAME,
    CONF_PIDS,
    DEFAULT_INTERVAL,
    DOMAIN,
)
from .pids import PIDS

DEFAULT_PIDS = ["05", "0C", "0D", "11", "06", "07", "42", "0F", "2F", "5C"]


def _is_obd_adapter(info: BluetoothServiceInfoBleak) -> bool:
    """Фильтр по имени advertising. Generic service UUID (FFF0/FFE0/18F0) НЕ
    используем — их шлют многие BLE-устройства (BMS, мониторы АКБ и т.д.),
    был бы false-positive. Если адаптер нестандартный — вводят MAC вручную.
    """
    name = (info.name or "").lower()
    return any(s in name for s in (
        "vlink", "vgate", "icar", "obd", "elm327",
        "veepeak", "vlinker",
    ))


def _pid_selector():
    options = [
        SelectOptionDict(value=h, label=f"{h} — {p.name}")
        for h, p in PIDS.items()
    ]
    return SelectSelector(
        SelectSelectorConfig(
            options=options,
            mode=SelectSelectorMode.DROPDOWN,
            multiple=True,
        )
    )


def _interval_selector():
    return NumberSelector(
        NumberSelectorConfig(
            min=10, max=3600, step=5, mode=NumberSelectorMode.BOX,
            unit_of_measurement="s",
        )
    )


class Obd2BleConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._address: str | None = None
        self._name: str | None = None
        self._discovered: dict[str, str] = {}

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> FlowResult:
        if not _is_obd_adapter(discovery_info):
            return self.async_abort(reason="not_supported")
        await self.async_set_unique_id(discovery_info.address)
        self._abort_if_unique_id_configured()
        self._address = discovery_info.address
        self._name = discovery_info.name or "OBD2"
        self.context["title_placeholders"] = {"name": self._name}
        return await self.async_step_user()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            address = (user_input.get(CONF_ADDRESS) or self._address or "").upper()
            if not address:
                errors[CONF_ADDRESS] = "address_required"
            else:
                await self.async_set_unique_id(address)
                self._abort_if_unique_id_configured()
                interval = int(user_input.get(CONF_INTERVAL, DEFAULT_INTERVAL))
                pids = user_input.get(CONF_PIDS) or DEFAULT_PIDS
                return self.async_create_entry(
                    title=user_input.get(CONF_NAME, "OBD2"),
                    data={
                        CONF_ADDRESS: address,
                        CONF_NAME: user_input.get(CONF_NAME, "OBD2"),
                        CONF_INTERVAL: interval,
                        CONF_PIDS: pids,
                    },
                )

        # Если bluetooth-discovery дал нам адрес — поле прячем, иначе показываем
        if self._address is None:
            for info in async_discovered_service_info(self.hass):
                if _is_obd_adapter(info) and info.address not in self._discovered:
                    self._discovered[info.address] = f"{info.name or 'OBD2'} ({info.address})"

            if self._discovered:
                schema = vol.Schema({
                    vol.Required(CONF_ADDRESS): vol.In(self._discovered),
                    vol.Optional(CONF_NAME, default="OBD2"): str,
                    vol.Required(CONF_INTERVAL, default=DEFAULT_INTERVAL): _interval_selector(),
                    vol.Required(CONF_PIDS, default=DEFAULT_PIDS): _pid_selector(),
                })
            else:
                schema = vol.Schema({
                    vol.Required(CONF_ADDRESS): str,
                    vol.Optional(CONF_NAME, default="OBD2"): str,
                    vol.Required(CONF_INTERVAL, default=DEFAULT_INTERVAL): _interval_selector(),
                    vol.Required(CONF_PIDS, default=DEFAULT_PIDS): _pid_selector(),
                })
            return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

        schema = vol.Schema({
            vol.Optional(CONF_NAME, default=self._name or "OBD2"): str,
            vol.Required(CONF_INTERVAL, default=DEFAULT_INTERVAL): _interval_selector(),
            vol.Required(CONF_PIDS, default=DEFAULT_PIDS): _pid_selector(),
        })
        return self.async_show_form(
            step_id="user", data_schema=schema,
            description_placeholders={"address": self._address or ""},
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return Obd2BleOptionsFlow(config_entry)


class Obd2BleOptionsFlow(OptionsFlow):
    def __init__(self, config_entry: ConfigEntry) -> None:
        self.config_entry = config_entry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        if user_input is not None:
            new_data = {
                **self.config_entry.data,
                CONF_INTERVAL: int(user_input[CONF_INTERVAL]),
                CONF_PIDS: user_input[CONF_PIDS],
            }
            self.hass.config_entries.async_update_entry(self.config_entry, data=new_data)
            await self.hass.config_entries.async_reload(self.config_entry.entry_id)
            return self.async_create_entry(title="", data={})

        cur_interval = self.config_entry.data.get(CONF_INTERVAL, DEFAULT_INTERVAL)
        cur_pids = self.config_entry.data.get(CONF_PIDS, DEFAULT_PIDS)
        schema = vol.Schema({
            vol.Required(CONF_INTERVAL, default=cur_interval): _interval_selector(),
            vol.Required(CONF_PIDS, default=cur_pids): _pid_selector(),
        })
        return self.async_show_form(step_id="init", data_schema=schema)
