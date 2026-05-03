"""Тонкий клиент ELM327-over-BLE.

Поддерживает:
- discovery подходящих GATT-характеристик из набора KNOWN_GATT,
- команды AT/OBD с ожиданием prompt-символа `>`,
- сборку фрагментированных ответов из нескольких BLE-нотификаций.
"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from bleak import BleakClient
from bleak.backends.device import BLEDevice
from bleak_retry_connector import BleakClientWithServiceCache, establish_connection

from .const import COMMAND_TIMEOUT, CONNECT_TIMEOUT, INIT_TIMEOUT, KNOWN_GATT

_LOGGER = logging.getLogger(__name__)


class ElmCommandError(Exception):
    """Команда не вернула prompt в отведённое время."""


class ElmClient:
    """Стейт-машина общения с ELM327. Создаётся под одну сессию."""

    def __init__(self, device: BLEDevice) -> None:
        self._device = device
        self._client: BleakClient | None = None
        self._notify_uuid: str | None = None
        self._write_uuid: str | None = None
        self._buf = ""
        self._prompt = asyncio.Event()

    def _on_notify(self, _sender, data: bytes | bytearray) -> None:
        self._buf += bytes(data).decode("utf-8", errors="replace")
        if ">" in self._buf:
            self._prompt.set()

    @asynccontextmanager
    async def connect(self):
        client: BleakClient = await establish_connection(
            BleakClientWithServiceCache,
            self._device,
            f"ELM327 {self._device.address}",
            max_attempts=3,
            timeout=CONNECT_TIMEOUT,
        )
        try:
            self._client = client
            await self._discover_chars()
            await client.start_notify(self._notify_uuid, self._on_notify)
            yield self
            try:
                await client.stop_notify(self._notify_uuid)
            except Exception:  # noqa: BLE001
                pass
        finally:
            try:
                await client.disconnect()
            except Exception:  # noqa: BLE001
                pass
            self._client = None

    async def _discover_chars(self) -> None:
        assert self._client is not None
        services_dict = {svc.uuid.lower(): svc for svc in self._client.services}
        # 1) пробуем известные триплеты
        for triplet in KNOWN_GATT:
            svc = services_dict.get(triplet["service"].lower())
            if not svc:
                continue
            chars_by_uuid = {c.uuid.lower(): c for c in svc.characteristics}
            n = chars_by_uuid.get(triplet["notify"].lower())
            w = chars_by_uuid.get(triplet["write"].lower())
            if n and w and "notify" in n.properties and (
                "write" in w.properties or "write-without-response" in w.properties
            ):
                self._notify_uuid = n.uuid
                self._write_uuid = w.uuid
                _LOGGER.debug("matched known GATT %s", triplet["service"])
                return
        # 2) fallback: сканим все characteristics
        for svc in self._client.services:
            n = next((c for c in svc.characteristics if "notify" in c.properties), None)
            w = next((c for c in svc.characteristics
                      if "write" in c.properties or "write-without-response" in c.properties),
                     None)
            if n and w:
                self._notify_uuid = n.uuid
                self._write_uuid = w.uuid
                _LOGGER.debug("fallback GATT in service %s", svc.uuid)
                return
        raise RuntimeError("No suitable GATT characteristics for ELM327 found")

    async def cmd(self, command: str, timeout: float = COMMAND_TIMEOUT) -> str:
        """Отправить команду, дождаться prompt `>` и вернуть очищенный ответ."""
        assert self._client is not None and self._write_uuid is not None
        self._buf = ""
        self._prompt.clear()
        await self._client.write_gatt_char(
            self._write_uuid, (command + "\r").encode(), response=False
        )
        try:
            await asyncio.wait_for(self._prompt.wait(), timeout=timeout)
        except asyncio.TimeoutError as err:
            raise ElmCommandError(
                f"no prompt within {timeout}s for {command!r}, buf={self._buf!r}"
            ) from err
        out = self._buf.replace(">", "").replace("\r", "\n").strip()
        # уберём эхо команды если оно как первая строка
        first_nl = out.find("\n")
        if first_nl != -1 and out[:first_nl].strip().upper() == command.strip().upper():
            out = out[first_nl + 1:].strip()
        return out

    async def init_session(self) -> None:
        """Базовая инициализация: reset, отключить эхо/переводы/пробелы/заголовки."""
        await self.cmd("ATZ", timeout=INIT_TIMEOUT)
        for c in ("ATE0", "ATL0", "ATS0", "ATH0", "ATSP0"):
            try:
                await self.cmd(c, timeout=COMMAND_TIMEOUT)
            except ElmCommandError as err:
                _LOGGER.warning("init step %s failed: %s", c, err)
