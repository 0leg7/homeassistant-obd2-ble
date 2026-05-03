"""Описания OBD-II PIDs и парсеры ответов.

Поддерживаем только Mode 01 (current data) PIDs, которые пригодятся как
сенсоры HA. Mode 03/07/09 обрабатываются отдельно в coordinator.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from homeassistant.const import (
    PERCENTAGE,
    REVOLUTIONS_PER_MINUTE,
    UnitOfElectricPotential,
    UnitOfLength,
    UnitOfPressure,
    UnitOfSpeed,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass


def _twos_byte(b: int) -> int:
    return b - 256 if b > 127 else b


def _parse_voltage_mv(data: bytes) -> float:
    # Control module voltage (PID 0x42): ((A*256)+B)/1000 в вольтах
    return (data[0] * 256 + data[1]) / 1000.0


def _parse_rpm(data: bytes) -> int:
    return (data[0] * 256 + data[1]) // 4


def _parse_temp_minus40(data: bytes) -> int:
    return data[0] - 40


def _parse_pct_a(data: bytes) -> float:
    return data[0] * 100.0 / 255.0


def _parse_speed(data: bytes) -> int:
    return data[0]


def _parse_fuel_trim(data: bytes) -> float:
    return (data[0] - 128) * 100.0 / 128.0


def _parse_throttle(data: bytes) -> float:
    return data[0] * 100.0 / 255.0


def _parse_word(data: bytes) -> int:
    return data[0] * 256 + data[1]


def _parse_pressure_kpa(data: bytes) -> int:
    return data[0]


@dataclass(frozen=True)
class PidDef:
    pid: str                  # двухзначный hex, например "0C"
    name: str                 # отображаемое имя
    translation_key: str      # ключ для translations (entity)
    expected_bytes: int       # сколько байт payload (для проверки)
    parse: Callable[[bytes], float | int]
    unit: str | None = None
    device_class: SensorDeviceClass | None = None
    state_class: SensorStateClass | None = SensorStateClass.MEASUREMENT
    suggested_precision: int | None = None
    icon: str | None = None


# Канон PID-ов: ключ — hex без префикса '01'
PIDS: dict[str, PidDef] = {
    "04": PidDef("04", "Engine load", "engine_load", 1, _parse_pct_a, PERCENTAGE,
                 None, suggested_precision=1, icon="mdi:engine"),
    "05": PidDef("05", "Coolant temperature", "coolant_temp", 1, _parse_temp_minus40,
                 UnitOfTemperature.CELSIUS, SensorDeviceClass.TEMPERATURE),
    "06": PidDef("06", "Short-term fuel trim B1", "stft_b1", 1, _parse_fuel_trim,
                 PERCENTAGE, None, suggested_precision=1, icon="mdi:percent"),
    "07": PidDef("07", "Long-term fuel trim B1", "ltft_b1", 1, _parse_fuel_trim,
                 PERCENTAGE, None, suggested_precision=1, icon="mdi:percent"),
    "0B": PidDef("0B", "Intake manifold pressure", "intake_map", 1, _parse_pressure_kpa,
                 UnitOfPressure.KPA, SensorDeviceClass.PRESSURE),
    "0C": PidDef("0C", "Engine RPM", "rpm", 2, _parse_rpm, REVOLUTIONS_PER_MINUTE,
                 None, icon="mdi:gauge"),
    "0D": PidDef("0D", "Vehicle speed", "speed", 1, _parse_speed,
                 UnitOfSpeed.KILOMETERS_PER_HOUR, SensorDeviceClass.SPEED),
    "0F": PidDef("0F", "Intake air temperature", "intake_air_temp", 1, _parse_temp_minus40,
                 UnitOfTemperature.CELSIUS, SensorDeviceClass.TEMPERATURE),
    "11": PidDef("11", "Throttle position", "throttle", 1, _parse_throttle,
                 PERCENTAGE, None, suggested_precision=1, icon="mdi:car-cruise-control"),
    "1F": PidDef("1F", "Run time since start", "run_time", 2, _parse_word,
                 UnitOfTime.SECONDS, SensorDeviceClass.DURATION,
                 SensorStateClass.MEASUREMENT, icon="mdi:timer-outline"),
    "21": PidDef("21", "Distance with MIL on", "distance_mil_on", 2, _parse_word,
                 UnitOfLength.KILOMETERS, SensorDeviceClass.DISTANCE,
                 SensorStateClass.MEASUREMENT, icon="mdi:engine-outline"),
    "2F": PidDef("2F", "Fuel level", "fuel_level", 1, _parse_throttle,
                 PERCENTAGE, None, suggested_precision=1, icon="mdi:gas-station"),
    "31": PidDef("31", "Distance since codes cleared", "distance_clear", 2, _parse_word,
                 UnitOfLength.KILOMETERS, SensorDeviceClass.DISTANCE,
                 SensorStateClass.MEASUREMENT, icon="mdi:road-variant"),
    "42": PidDef("42", "Control module voltage", "control_voltage", 2, _parse_voltage_mv,
                 UnitOfElectricPotential.VOLT, SensorDeviceClass.VOLTAGE,
                 SensorStateClass.MEASUREMENT, suggested_precision=2),
    "46": PidDef("46", "Ambient air temperature", "ambient_temp", 1, _parse_temp_minus40,
                 UnitOfTemperature.CELSIUS, SensorDeviceClass.TEMPERATURE),
    "4D": PidDef("4D", "Time with MIL on", "time_mil_on", 2, _parse_word,
                 UnitOfTime.MINUTES, SensorDeviceClass.DURATION,
                 SensorStateClass.MEASUREMENT, icon="mdi:engine-outline"),
    "5C": PidDef("5C", "Engine oil temperature", "oil_temp", 1, _parse_temp_minus40,
                 UnitOfTemperature.CELSIUS, SensorDeviceClass.TEMPERATURE),
}


def parse_supported_mask(payload_hex: str, base_pid: int) -> set[int]:
    """Распарсить ответ 0100/0120/0140 в множество поддерживаемых PIDs.

    payload_hex — 8 hex-символов = 4 байта = 32 бита.
    base_pid — стартовый pid (0x01 для 0100, 0x21 для 0120, 0x41 для 0140).
    """
    try:
        data = bytes.fromhex(payload_hex)
    except ValueError:
        return set()
    if len(data) != 4:
        return set()
    out: set[int] = set()
    for i, byte in enumerate(data):
        for bit in range(8):
            if byte & (0x80 >> bit):
                out.add(base_pid + i * 8 + bit)
    return out


def parse_response_payload(pid_hex: str, body_hex: str) -> bytes | None:
    """Из строки ответа `41XXAABB...` вытащить только payload AABB...

    body_hex — уже очищенная hex-строка без `>`/пробелов/CRLF.
    Возвращает None если ответ не подходит (CAN ERROR, NO DATA и т.п.).
    """
    body_hex = body_hex.upper().replace(" ", "")
    head = "41" + pid_hex.upper()
    # Может быть несколько ECU с одинаковым PID-ответом, склеенным.
    # Берём первое вхождение.
    idx = body_hex.find(head)
    if idx < 0:
        return None
    payload_hex = body_hex[idx + len(head):]
    # Иногда после payload идёт мусор от другого ECU; обрезаем по ожидаемой длине
    pid_def = PIDS.get(pid_hex.upper())
    if pid_def is not None:
        n = pid_def.expected_bytes * 2
        payload_hex = payload_hex[:n]
    try:
        return bytes.fromhex(payload_hex)
    except ValueError:
        return None


def parse_dtc_codes(body_hex: str) -> list[str]:
    """Распарсить ответ Mode 03/07 в список кодов P0XXX/C0XXX/B0XXX/U0XXX.

    Формат: 43NN <2 байта на код>... или 47NN <2 байта на код>...
    NN — число кодов (но не всегда корректно, иногда 00).
    """
    body_hex = body_hex.upper().replace(" ", "")
    # Найти все вхождения 43 или 47
    out: list[str] = []
    idx = 0
    while idx < len(body_hex) - 1:
        head = body_hex[idx:idx+2]
        if head not in ("43", "47"):
            idx += 2
            continue
        # пропускаем 43NN или 47NN, читаем последовательность 2-байт кодов
        idx += 4  # skip mode + count
        while idx + 4 <= len(body_hex):
            chunk = body_hex[idx:idx+4]
            if chunk == "0000":
                idx += 4
                continue
            if not all(c in "0123456789ABCDEF" for c in chunk):
                break
            try:
                a, b = int(chunk[:2], 16), int(chunk[2:], 16)
            except ValueError:
                break
            type_map = {0: "P", 1: "C", 2: "B", 3: "U"}
            t = type_map[(a >> 6) & 0x3]
            n1 = (a >> 4) & 0x3
            code = f"{t}{n1}{a & 0x0F:X}{b:02X}"
            if code not in out:
                out.append(code)
            idx += 4
        # после этого блока могут идти ответы от другого ECU — продолжаем
    return out
