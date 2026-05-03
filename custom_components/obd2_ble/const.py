"""Константы интеграции OBD-II BLE."""
from __future__ import annotations

DOMAIN = "obd2_ble"
MANUFACTURER = "Generic"
MODEL = "ELM327-BLE"

CONF_ADDRESS = "address"
CONF_NAME = "name"
CONF_INTERVAL = "interval"
CONF_PIDS = "pids"

DEFAULT_INTERVAL = 60  # секунд между опросами

# Известные триплеты (notify, write) UUID для разных моделей ELM327-BLE.
# Подбираются по факту после connect — берём первую характеристику с notify
# и первую с write/write-without-response, если она в том же service.
KNOWN_GATT = [
    # Vgate iCar Pro (BLE 4.0) и многие клоны
    {
        "service": "000018f0-0000-1000-8000-00805f9b34fb",
        "notify": "00002af0-0000-1000-8000-00805f9b34fb",
        "write": "00002af1-0000-1000-8000-00805f9b34fb",
    },
    # Veepeak / некоторые HM-10-based ELM327
    {
        "service": "0000fff0-0000-1000-8000-00805f9b34fb",
        "notify": "0000fff1-0000-1000-8000-00805f9b34fb",
        "write": "0000fff2-0000-1000-8000-00805f9b34fb",
    },
    # JDY-08 / классический BLE-uart
    {
        "service": "0000ffe0-0000-1000-8000-00805f9b34fb",
        "notify": "0000ffe1-0000-1000-8000-00805f9b34fb",
        "write": "0000ffe1-0000-1000-8000-00805f9b34fb",
    },
]

# Тайминги
CONNECT_TIMEOUT = 25.0
COMMAND_TIMEOUT = 4.0
INIT_TIMEOUT = 6.0
RECONNECT_BACKOFF_MIN = 30.0
RECONNECT_BACKOFF_MAX = 1800.0
