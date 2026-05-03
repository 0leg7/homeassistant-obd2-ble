# Home Assistant — OBD-II Bluetooth LE

Custom-component для Home Assistant, который читает параметры автомобиля
(RPM, скорость, температура, fuel trim, DTC и т.д.) с **любого ELM327-совместимого
BLE OBD-II адаптера** напрямую через встроенный BLE Home Assistant
(или через ESPHome bluetooth_proxy).

Никаких облаков, никаких приложений на телефоне. Один скрипт прямо в HA.

## Подтверждённый адаптер (на котором тестировалось)

![Vgate iCar Pro OBDII Diagnostic Interface](docs/vgate-icar-pro.jpg)

**Vgate iCar Pro — OBDII Diagnostic Interface** (маркировка `BT + Android` на корпусе, три LED: синий/зелёный/красный).

Фактически dual-mode: реклама в BLE (видится в эфире как `IOS-Vlink`), параллельно поддерживает Bluetooth Classic SPP для родного приложения Vgate. Наша интеграция использует **BLE-канал**, через `bleak`.

**Подтверждённая GATT-схема:**

```text
Service 000018f0-0000-1000-8000-00805f9b34fb
  Char 00002af0-... [notify, indicate]      — приём ответов от ELM327
  Char 00002af1-... [write, write-without-response]  — отправка AT/OBD команд
```

**Подтверждённые тестами на SsangYong Korando (Mode 01):**

DTC (Mode 03/07), supported PIDs (`0100/0120/0140`), VIN (`0902`), engine load, coolant/intake/oil temp, RPM, speed, throttle, MAP, fuel trim B1 short/long, control module voltage (`0142`), run time, distance with MIL on, fuel level.

## Совместимые но не тестировались

Любой другой ELM327-over-BLE с одной из стандартных GATT-схем подхватится автоматически (интеграция возьмёт первую `notify`-характеристику и первую `write`-характеристику в одном сервисе):

1. Veepeak и аналоги на HM-10 — service `0000fff0` / notify/write `fff1/fff2`
2. JDY-08-based клоны — service `0000ffe0` / `ffe1`

## Что НЕ подойдёт

- ELM327 с **Bluetooth Classic SPP** (старые синие из 2010-х за 300–500 ₽) — HA Bluetooth integration их не видит вообще, нужен ESP32-мост BT-SPP.
- **Autel AP200** — формально BLE-реклама, но реальный обмен через Bluetooth Classic SPP под фирменное приложение MaxiAP200. Прямая интеграция в HA невозможна.
- Любые «фирменные» адаптеры с проприетарным протоколом (Launch X431, OBDLink MX (без +) и т.п.) — у них своё приложение, не ELM327 GATT.

## Возможности

- **Сенсоры по выбранным PIDs** (Mode 01) — RPM, скорость, температура охлаждения/впуска/масла, дроссельная заслонка, fuel trim B1, MAP, voltage от ECU, уровень топлива, температура за бортом, run time, distance with MIL on и др.
- **DTC** — два сенсора с количеством активных и pending ошибок; список кодов в `extra_state_attributes.codes`.
- **Auto-discovery** через Bluetooth integration HA: воткнул адаптер с зажиганием — HA сам предложит добавить.
- **Сервис `obd2_ble.read_now`** — форсированный опрос по требованию (для автоматизаций «после поездки» и т.п.).
- **Сервис `obd2_ble.clear_dtc`** — стереть DTC (Mode 04). **ОСТОРОЖНО**: сбрасывает readiness monitors.
- **Перевод UI на русский**.

## Установка через HACS

1. HACS → Integrations → меню (3 точки) → Custom repositories.
2. URL: `https://github.com/0leg7/homeassistant-obd2-ble`, тип `Integration`.
3. Установить «OBD-II Bluetooth LE».
4. Перезагрузить Home Assistant.
5. Settings → Devices & services → **+ Add integration** → найти «OBD-II Bluetooth LE».

## Установка вручную

Скопировать `custom_components/obd2_ble/` в `config/custom_components/obd2_ble/` и перезагрузить HA.

## Настройка

При добавлении интеграции:

1. Если адаптер в эфире — он будет в выпадающем списке. Выбрать.
2. Иначе ввести MAC вручную.
3. Указать имя устройства (для UI), интервал опроса в секундах и список PIDs.

Интервал и список PIDs можно поменять в любой момент через **Configure** на карточке интеграции.

## Расход АКБ автомобиля

ELM327 при подключении тянет **50–200 мА** в активном режиме. Это значит:

- Polling раз в 5 минут (300 сек) на 3-секундную сессию = средний доп. ток ~1 мА → ~0.04 % АКБ в сутки. Безопасно.
- Polling раз в минуту = средний ~5 мА → ~0.2 % АКБ в сутки. Тоже норм.
- Постоянный коннект (continuous) — **посадит АКБ за пару дней**. Не рекомендуется.

**Идеальный сценарий — триггер по напряжению с пассивного монитора АКБ типа Konnwei BK300** (см. соседний репозиторий [`homeassistant-bk300`](https://github.com/0leg7/homeassistant-bk300)):

```yaml
- id: obd_read_when_engine_runs
  trigger:
    - platform: numeric_state
      entity_id: sensor.akb_korando_battery_voltage
      above: 13.5
      for: "00:00:30"
  action:
    - service: obd2_ble.read_now
```

Двигатель работает (генератор заряжает АКБ → voltage > 13.5 В) → читаем OBD. Двигатель заглушен → не дёргаем адаптер.

## Что внутри

- BLE-стек на `bleak` через `homeassistant.components.bluetooth` (ESPHome bluetooth_proxy «из коробки»).
- Минимальный собственный ELM-клиент (~150 строк) — без зависимости от `python-OBD`.
- При первом коннекте опрашивает Mode 01 PIDs `0100/0120/0140` для понимания supported PIDs автомобиля; читает только то что машина реально умеет.
- При unavailable адаптера — exponential backoff.

## Добавить новый PID

Открыть [`pids.py`](custom_components/obd2_ble/pids.py), добавить запись в словарь `PIDS` (формула + единицы + device_class + translation_key), добавить перевод в `translations/{en,ru}.json`. Готово.

## Лицензия

MIT — см. [LICENSE](LICENSE).

## Дисклеймер

Не аффилирован с Vgate, Veepeak, Autel или иными производителями адаптеров. Названия — собственность правообладателей. Сервис `clear_dtc` сбрасывает readiness monitors — используйте только если понимаете последствия для тех. осмотра.
