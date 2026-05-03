"""OBD-II Bluetooth LE — интеграция Home Assistant."""
from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ConfigEntryNotReady

from .const import CONF_ADDRESS, CONF_INTERVAL, CONF_PIDS, DEFAULT_INTERVAL, DOMAIN
from .coordinator import ObdCoordinator

_LOGGER = logging.getLogger(__name__)
PLATFORMS: list[Platform] = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    address: str = entry.data[CONF_ADDRESS]
    interval = int(entry.data.get(CONF_INTERVAL, DEFAULT_INTERVAL))
    pids = list(entry.data.get(CONF_PIDS, []))

    coordinator = ObdCoordinator(hass, address, interval, pids)
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator

    try:
        await coordinator.async_config_entry_first_refresh()
    except Exception as err:  # noqa: BLE001
        # Адаптер может быть оффлайн (зажигание выключено) при старте HA —
        # это нормально. Не падаем, дадим coordinator переподключиться позже.
        _LOGGER.warning("first refresh failed for %s: %s", address, err)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    # Регистрируем сервисы (только один раз на домен)
    if not hass.services.has_service(DOMAIN, "read_now"):
        async def read_now(call: ServiceCall) -> None:
            entry_id = call.data.get("entry_id")
            for eid, coord in hass.data.get(DOMAIN, {}).items():
                if entry_id is None or eid == entry_id:
                    await coord.async_request_refresh()

        async def clear_dtc(call: ServiceCall) -> None:
            entry_id = call.data.get("entry_id")
            for eid, coord in hass.data.get(DOMAIN, {}).items():
                if entry_id is None or eid == entry_id:
                    await coord.async_clear_dtc()

        hass.services.async_register(DOMAIN, "read_now", read_now)
        hass.services.async_register(DOMAIN, "clear_dtc", clear_dtc)

    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        hass.data[DOMAIN].pop(entry.entry_id, None)
    return unloaded
