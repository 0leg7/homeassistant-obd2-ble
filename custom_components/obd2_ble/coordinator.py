"""Координатор опроса OBD-II адаптера по BLE.

Цикл опроса:
1) connect → init_session → ATDP (определить протокол) → 0100/0120/0140 (поддержка PIDs)
2) для каждого выбранного PID: отправить команду, распарсить ответ
3) Mode 03 (DTC) — раз в N циклов или явно по сервису
4) disconnect

Если адаптер недоступен — экспоненциальный backoff.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    DEFAULT_INTERVAL,
    DOMAIN,
    RECONNECT_BACKOFF_MAX,
    RECONNECT_BACKOFF_MIN,
)
from .elm_client import ElmClient, ElmCommandError
from .pids import (
    PIDS,
    PidDef,
    parse_dtc_codes,
    parse_response_payload,
    parse_supported_mask,
)

_LOGGER = logging.getLogger(__name__)


@dataclass
class ObdData:
    voltage: float | None = None
    values: dict[str, float | int] = field(default_factory=dict)  # pid_hex → value
    dtc_active: list[str] = field(default_factory=list)
    dtc_pending: list[str] = field(default_factory=list)
    supported_pids: set[int] = field(default_factory=set)
    protocol: str | None = None
    elm_version: str | None = None
    vin: str | None = None
    last_seen: datetime | None = None


class ObdCoordinator(DataUpdateCoordinator[ObdData]):
    """One-shot polling координатор."""

    def __init__(
        self,
        hass: HomeAssistant,
        address: str,
        interval_seconds: int,
        pid_list: list[str],
    ) -> None:
        self.address = address.upper()
        self.pid_list = [p.upper() for p in pid_list]
        self._data = ObdData()
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{address}",
            update_interval=timedelta(seconds=interval_seconds or DEFAULT_INTERVAL),
        )

    def _resolve_device(self):
        return bluetooth.async_ble_device_from_address(
            self.hass, self.address, connectable=True
        )

    async def _async_update_data(self) -> ObdData:
        device = self._resolve_device()
        if device is None:
            raise UpdateFailed(f"OBD-адаптер {self.address} не виден в эфире")

        client = ElmClient(device)
        try:
            async with client.connect():
                # Базовая инициализация
                try:
                    await client.init_session()
                except ElmCommandError as err:
                    raise UpdateFailed(f"init failed: {err}") from err

                self._data.elm_version = await self._safe_cmd(client, "ATI")
                self._data.protocol = await self._safe_cmd(client, "ATDP")

                # Поддерживаемые PIDs
                supported = set()
                for cmd, base in (("0100", 0x01), ("0120", 0x21), ("0140", 0x41)):
                    resp = await self._safe_cmd(client, cmd)
                    head = "41" + cmd[2:]
                    idx = resp.upper().find(head)
                    if idx >= 0:
                        payload_hex = resp.upper()[idx + 4: idx + 12]
                        supported |= parse_supported_mask(payload_hex, base)
                self._data.supported_pids = supported

                # Сброс старых значений отсутствующих PIDs
                values: dict[str, float | int] = {}

                # Опрос выбранных PIDs
                for pid_hex in self.pid_list:
                    if pid_hex not in PIDS:
                        continue
                    pid_int = int(pid_hex, 16)
                    if pid_int not in supported:
                        continue
                    pdef: PidDef = PIDS[pid_hex]
                    resp = await self._safe_cmd(client, "01" + pid_hex)
                    payload = parse_response_payload(pid_hex, resp)
                    if payload is None or len(payload) < pdef.expected_bytes:
                        continue
                    try:
                        values[pid_hex] = pdef.parse(payload)
                    except Exception as err:  # noqa: BLE001
                        _LOGGER.debug("parse error for PID %s: %s", pid_hex, err)
                        continue

                self._data.values = values

                # Mode 03 / 07
                resp_03 = await self._safe_cmd(client, "03")
                self._data.dtc_active = parse_dtc_codes(resp_03)
                resp_07 = await self._safe_cmd(client, "07")
                self._data.dtc_pending = parse_dtc_codes(resp_07)

                self._data.last_seen = datetime.now(timezone.utc)
                return self._data
        except UpdateFailed:
            raise
        except Exception as err:
            raise UpdateFailed(f"OBD session failed: {err}") from err

    async def _safe_cmd(self, client: ElmClient, command: str, timeout: float = 4.0) -> str:
        try:
            return await client.cmd(command, timeout=timeout)
        except ElmCommandError as err:
            _LOGGER.debug("cmd %s timeout: %s", command, err)
            return ""

    async def async_clear_dtc(self) -> bool:
        """Сервис: Mode 04 — стереть DTC (включая readiness monitors!).

        ВНИМАНИЕ: это сбрасывает не только коды, но и эмиссионные мониторы
        — следующий тех. осмотр может потребовать повторного «прогона» циклов.
        """
        device = self._resolve_device()
        if device is None:
            return False
        client = ElmClient(device)
        async with client.connect():
            await client.init_session()
            try:
                await client.cmd("04", timeout=5.0)
                return True
            except ElmCommandError:
                return False
