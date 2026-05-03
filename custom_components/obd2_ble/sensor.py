"""Сенсоры OBD-II BLE."""
from __future__ import annotations

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_ADDRESS, CONF_NAME, CONF_PIDS, DOMAIN, MANUFACTURER, MODEL
from .coordinator import ObdCoordinator
from .pids import PIDS, PidDef


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: ObdCoordinator = hass.data[DOMAIN][entry.entry_id]
    name = entry.data.get(CONF_NAME, "OBD2")
    address = entry.data[CONF_ADDRESS]
    selected = [p.upper() for p in entry.data.get(CONF_PIDS, [])]

    entities: list[SensorEntity] = []
    for pid_hex in selected:
        if pid_hex not in PIDS:
            continue
        entities.append(ObdPidSensor(coordinator, address, name, PIDS[pid_hex]))
    entities.append(ObdDtcSensor(coordinator, address, name, "active"))
    entities.append(ObdDtcSensor(coordinator, address, name, "pending"))
    async_add_entities(entities)


def _device_info(address: str, name: str, coordinator: ObdCoordinator) -> DeviceInfo:
    info = DeviceInfo(
        identifiers={(DOMAIN, address)},
        name=name,
        manufacturer=MANUFACTURER,
        model=coordinator.data.elm_version or MODEL if coordinator.data else MODEL,
        connections={("bluetooth", address)},
    )
    if coordinator.data and coordinator.data.vin:
        info["serial_number"] = coordinator.data.vin
    return info


class ObdPidSensor(CoordinatorEntity[ObdCoordinator], SensorEntity):
    """Сенсор для одного OBD-II PID."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: ObdCoordinator,
        address: str,
        device_name: str,
        pdef: PidDef,
    ) -> None:
        super().__init__(coordinator)
        self._pdef = pdef
        self._device_name = device_name
        self._address = address
        self._attr_unique_id = f"{address}_{pdef.pid}"
        self._attr_translation_key = pdef.translation_key
        if pdef.unit:
            self._attr_native_unit_of_measurement = pdef.unit
        if pdef.device_class:
            self._attr_device_class = pdef.device_class
        if pdef.state_class:
            self._attr_state_class = pdef.state_class
        if pdef.suggested_precision is not None:
            self._attr_suggested_display_precision = pdef.suggested_precision
        if pdef.icon:
            self._attr_icon = pdef.icon

    @property
    def device_info(self) -> DeviceInfo:
        return _device_info(self._address, self._device_name, self.coordinator)

    @property
    def native_value(self):
        if not self.coordinator.data:
            return None
        return self.coordinator.data.values.get(self._pdef.pid)

    @property
    def available(self) -> bool:
        return (
            super().available
            and self.coordinator.data is not None
            and self._pdef.pid in self.coordinator.data.values
        )


class ObdDtcSensor(CoordinatorEntity[ObdCoordinator], SensorEntity):
    """Сенсор количества DTC (active или pending). Список кодов — в attributes."""

    _attr_has_entity_name = True
    _attr_icon = "mdi:engine-outline"

    def __init__(
        self,
        coordinator: ObdCoordinator,
        address: str,
        device_name: str,
        kind: str,  # "active" | "pending"
    ) -> None:
        super().__init__(coordinator)
        self._device_name = device_name
        self._address = address
        self._kind = kind
        self._attr_unique_id = f"{address}_dtc_{kind}"
        self._attr_translation_key = f"dtc_{kind}"

    @property
    def device_info(self) -> DeviceInfo:
        return _device_info(self._address, self._device_name, self.coordinator)

    @property
    def native_value(self) -> int | None:
        if not self.coordinator.data:
            return None
        codes = (
            self.coordinator.data.dtc_active
            if self._kind == "active"
            else self.coordinator.data.dtc_pending
        )
        return len(codes)

    @property
    def extra_state_attributes(self) -> dict[str, list[str]]:
        if not self.coordinator.data:
            return {}
        codes = (
            self.coordinator.data.dtc_active
            if self._kind == "active"
            else self.coordinator.data.dtc_pending
        )
        return {"codes": codes}
