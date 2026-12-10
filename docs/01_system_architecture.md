# 1. Архитектура системы

> English version: [docs/en/01_system_architecture.md](en/01_system_architecture.md)

**Статус:** фаза 1 (design freeze). **Область:** пассивный многодиапазонный мониторинг RF-угроз.

## 1.1 Назначение и границы

Система последовательно сканирует четыре частотных направления:

| Направление | Полоса | Ключевая особенность |
|---|---|---|
| Ku-band | 12–18 ГГц | внешний downconverter, 6 ГГц непрерывного спектра |
| K-band | 18–27 ГГц | внешний downconverter, YIG-tracking, 24 ГГц — приоритетная зона внутри K |
| ISM 2.4 GHz | 2400–2483.5 МГц | прямой приём, плотная гражданская обстановка |
| GNSS L-band | 1160–1300 и 1550–1620 МГц | 8 окон, внешний GNSS-приёмник как источник навигационных измерений |

Система **не** является средством радиоподавления, не передаёт сигналы и не управляет передатчиками. «Подтверждение» в этом документе — уровень системной уверенности, а не юридическое доказательство и не атрибуция источника.

## 1.2 Принципы архитектуры

1. **Пассивность по конструкции.** `SDRDevice` не имеет TX-методов; TX-потоки не создаются; HackRF/USRP используются только в RX-режиме; передающий порт аппаратно не подключён.
2. **Изоляция диапазонов.** Каждый band module имеет собственные SDR-параметры, профиль калибровки, FFT, фильтры, детекторы, пороги, ML-модель и журнал. Общими являются только контракты, планировщик, fusion и хранилище.
3. **Доказательная лестница.** Обнаружение аномалии, обнаружение помехи, подозрительный сигнал, признаки spoofing и подтверждение — разные состояния с разными правилами перехода.
4. **Проверяемое покрытие.** Настройка центральной частоты — это `TUNED_UNVERIFIED`, а не подтверждение приёма всего диапазона. В план попадают только плитки со статусом `VERIFIED`.
5. **Адаптивность без голодания.** Угроза меняет приоритеты и dwell, но не блокирует обязательные слоты и не останавливает цикл.
6. **Simulation parity.** Симулятор реализует те же интерфейсы, что и hardware; алгоритмы не знают, откуда пришли IQ.
7. **Наблюдаемость.** Каждое решение имеет provenance: какие признаки, какой профиль, какая модель, какая калибровка, какой timestamp.

## 1.3 Блок-схема

![Блок-схема системы](diagrams/system_architecture.png)

SVG-версия: [system_architecture.svg](diagrams/system_architecture.svg).

Слои:

| Слой | Компоненты | Ответственность |
|---|---|---|
| RF front-end | антенны, limiter, LNA, BPF, downconverter, splitter, bias tee | привести принимаемый спектр в полосу SDR, защитить от перегрузки |
| SDR abstraction | `SDRDevice`, drivers UHD/SoapySDR/HackRF/RTL-SDR, `SimulatedSDR` | единый RX-интерфейс, readback, health |
| Assurance | `CapabilityRegistry`, `CalibrationManager`, `CoverageAttestation`, `HealthMonitor` | доказать, что тракт реально принимает заявленные плитки |
| Control | `ScanPlanner`, `CycleBudget`, `AcquisitionFSM`, `DSPWorkerPool` | последовательное сканирование, приоритеты, повторы |
| Per-band | `KuBandModule`, `KBandModule`, `Ism24BandModule`, `GnssBandModule` | собственные FFT, фильтры, детекторы, ML, журнал |
| Fusion | `FusionEngine`, `EventManager` | объединение evidence, tiers, hysteresis, события |
| Data/UI | SQLite WAL, IQ snippets, PyQt6/PyQtGraph | хранение, визуализация, операторский review |
| External | GNSS receiver UBX/NMEA/PPS | навигационные измерения для GNSS spoofing |
| Simulation | `SimulatedSDR`, scenario player, simulated GNSS | тесты и демо без hardware |

## 1.4 Поток выполнения (14 шагов)

| # | Шаг | Компонент | Выход |
|---|---|---|---|
| 1 | Инициализация SDR | `SDRDevice.open()` + `CapabilityRegistry` | открытые устройства, заявленные возможности |
| 2 | Проверка состояния трактов | `HealthMonitor` + preflight | `HardwareHealth`, статус `VERIFIED/PARTIAL/FAILED` |
| 3 | Загрузка конфигурации | `ConfigLoader` + `BandProfile` | 4 профиля + 24 ГГц priority + GNSS windows |
| 4 | Запуск последовательного сканирования | `ScanScheduler` | `ScanPlan` на цикл |
| 5 | Получение IQ | `SDRDevice.read()` | `IQFrame` с fc, fs, gain, timestamp |
| 6 | FFT и PSD | `dsp.psd` | `PSDFrame` + `N_hat`, CFAR threshold |
| 7 | Спектральные характеристики | `dsp.features` | `SpectralFeatures` |
| 8 | Анализ Jamming | band-specific jamming detector | `Evidence(claim=JAMMING_*)` |
| 9 | Анализ Spoofing | `RFSpoofingIndicatorDetector` + `GNSSSpoofingDetector` | `Evidence(claim=SPOOFING_*)` |
| 10 | Классификатор/объединение | per-band ML + `FusionEngine` | `ThreatAssessment` |
| 11 | Сохранение | `EventRepository` + async writer | SQLite records, band journal |
| 12 | Повторное сканирование | `RetryPolicy` + token bucket | приоритетная задача на участок |
| 13 | Переход к следующему сегменту | `ScanPlanner.rotate()` | следующий слот |
| 14 | Повтор цикла | `ScanScheduler.loop()` | новый цикл без остановки |

Шаги 8 и 9 выполняются для каждого диапазона. Шаг 10 — общий модуль объединения, но он не заменяет per-band ML: каждый диапазон отдаёт свои калиброванные вероятности и признаки.

## 1.5 Частотный план

### Ku, K и 24 ГГц

| Направление | Полоса, ГГц | Ширина | Плитка | Плиток | SDR/IF |
|---|---|---:|---:|---:|---|
| Ku | 12.0–18.0 | 6000 МГц | 40 МГц | 167 | IF 3.5 ГГц, 50 Msps |
| K | 18.0–27.0 | 9000 МГц | 40 МГц | 250 | IF 3.5 ГГц, 50 Msps |
| 24 ГГц priority | 24.0–24.25 | 250 МГц | 40 МГц | 7 | внутри K, отдельный dwell 50 мс |

Плитки перекрываются на 10%: шаг 36 МГц, `N = ceil((W − B)/36) + 1`.
Для Ku: `ceil(5960/36)+1 = 167`; для K: `ceil(8960/36)+1 = 250`.

**24 ГГц — не пятый диапазон.** Это `priority_zone` с `parent_band_id = k_band`. K-сканирование по-прежнему проходит через 24 ГГц; priority-зона добавляет отдельный мини-скан 7 плиток × 50 мс каждый цикл, собственный профиль `k24_priority_v1`, пороги и журнал `k_24.jsonl`. Это позволяет не терять приоритетный участок, но не создаёт иллюзию непересекающегося диапазона.

### ISM 2.4 ГГц

| Полоса | Ширина | Плитка | Плиток | Примечание |
|---|---:|---:|---:|---|
| 2400–2483.5 МГц | 83.5 МГц | 40 МГц | 3 | step 36 МГц; прямой приём |

### GNSS L-band: 8 окон

| # | Центр, МГц | Ширина | Сигналы |
|---|---:|---:|---|
| 1 | 1176.45 | 40 МГц | GPS L5, Galileo E5a, BeiDou B2a |
| 2 | 1207.14 | 40 МГц | Galileo E5b, BeiDou B2b |
| 3 | 1237.00 | 40 МГц | GPS L2, GLONASS L2 |
| 4 | 1268.52 | 40 МГц | BeiDou B3I |
| 5 | 1278.75 | 40 МГц | Galileo E6 |
| 6 | 1561.098 | 40 МГц | BeiDou B1I |
| 7 | 1575.42 | 40 МГц | GPS L1, Galileo E1, BeiDou B1C |
| 8 | 1602.00 | 40 МГц | GLONASS L1 (FDMA) |

Окна 3 и 8 объединяют близкие сигналы, но анализ внутри окна — по поддиапазонам и созвездиям. Для GNSS используется отдельный внешний приёмник; SDR-монитор и приёмник делят одну антенну через splitter (с DC-развязкой).

## 1.6 Централизованное управление и per-band модули

`ScanScheduler` — единственный владелец последовательности. Он не содержит DSP-логики и не знает порогов. Он получает от каждого `BandModule`:

- список сегментов (`Segment`);
- стоимость dwell;
- приоритет;
- признаки необходимости повтора;
- ссылку на свой журнал.

| Параметр | Ku | K | 24 priority | ISM 2.4 | GNSS |
|---|---|---|---|---|---|
| SDR | IF 3.5 ГГц, 50 Msps | IF 3.5 ГГц, 50 Msps | IF 3.5 ГГц, 50 Msps | direct, 50 Msps | direct, 25/50 Msps |
| Калибровка | `ku_if_v1` | `k_if_yig_v1` | `k24_if_v1` | `ism24_direct_v1` | `gnss_front_v1` |
| FFT | 4096, Blackman-Harris, 50% | 4096, Blackman-Harris, 50% | 4096, Blackman-Harris, 50% | 2048, Hann, 50% | 8192, Hann, 50% |
| Фильтры | BPF 12–18, image reject | YIG tracking + IF BPF | YIG + 24 ГГц sub-band | BPF 2400–2500 | SAW + sub-band |
| Детектор | `KuJammingDetector` | `KJammingDetector` | `K24JammingDetector` | `Ism24JammingDetector` | `GnssJammingDetector` |
| Spoofing | `RFSpoofingIndicatorDetector` | то же, свой профиль | свой профиль | свой профиль | `GnssSpoofingDetector` |
| Порог Pfa | 1e-3 | 1e-3 | 1e-4 | 1e-2 | 1e-4 |
| ML | `ku_rf_v1` | `k_rf_v1` | `k24_rf_v1` | `ism24_rf_v1` | `gnss_rf_v1` + `gnss_nav_v1` |
| Журнал | `logs/bands/ku.jsonl` | `logs/bands/k.jsonl` | `logs/bands/k_24.jsonl` | `logs/bands/ism24.jsonl` | `logs/bands/gnss.jsonl` |

Значения — стартовые, а не универсальные. Они калибруются по площадке и версионируются вместе с моделью.

## 1.7 Проверка возможностей: `CoverageAttestation`

Ключевой инвариант: **`center_freq` — это не покрытие**.

Состояния плитки:

| Состояние | Значение | Допуск в план |
|---|---|---|
| `UNKNOWN` | возможностей нет данных | нет |
| `TUNED_UNVERIFIED` | частота выставлена, readback есть, приём не проверен | нет |
| `VERIFIED` | readback + LO lock + шум + image + NF + rate + timestamp проверены | да |
| `PARTIAL` | часть проверок пройдена, покрытие неполное | только с флагом degraded |
| `FAILED` | тракт не работает / LO не locked / перегрузка | нет |

`CoverageAttestation` содержит:

```text
band_id, tile_id, f_center, f_start, f_stop, if_center,
sdr_serial, downconverter_serial, firmware,
lo_freq, lo_locked, sample_rate_actual, bandwidth_actual,
noise_floor_dbm_hz, nf_db, image_rejection_db, p1db_dbm,
calibration_id, calibration_hash, measured_at, valid_until,
checks: {readback, noise, image, nf, rate, timestamp, saturation},
state
```

Preflight (при старте и после смены тракта):

1. Настроить low/mid/high каждой плитки.
2. Прочитать фактическую частоту и sample rate из драйвера, а не из конфига.
3. Проверить LO lock (если сенсор есть) и стабильность частоты.
4. Снять 1 с шума: DC offset, IQ imbalance, spurs, noise floor.
5. Сверить NF/image rejection с калибровочным профилем; в поле — с допуском.
6. Проверить, что timestamp/PPS доступны и монотонны.
7. Записать attestation с хешем; только после этого плитка становится `VERIFIED`.

Если плитка не прошла проверку, система не «делает вид», что сканирует: она публикует `HARDWARE_DEGRADED`/`COVERAGE_GAP` и продолжает остальные диапазоны.

## 1.8 Режимы работы

| Режим | Источник IQ | GNSS | Назначение |
|---|---|---|---|
| `simulation` | `SimulatedSDR` + scenario player | `SimulatedGNSSReceiver` | CI, демо, проверка алгоритмов |
| `replay` | IQ-файлы (SigMF/NumPy) | записанные измерения | воспроизводимость, разбор инцидентов |
| `hardware` | UHD/SoapySDR/HackRF/RTL-SDR | UBX/NMEA/PPS | эксплуатация |

Во всех режимах используется один и тот же `ScanScheduler`, один и тот же `BandModule` и один и тот же `FusionEngine`. Меняется только адаптер источника данных.

## 1.9 Ограничения

- Один приёмный канал не даёт пеленга и не подтверждает источник; для пространственного подтверждения нужен второй приёмник/антенна.
- `JAMMING_CONFIRMED` — системная уверенность, а не юридический вывод.
- GNSS spoofing нельзя подтвердить только по спектру: нужны навигационные измерения и, желательно, независимый опорный источник (сданная позиция, IMU, holdover-часы, второй приёмник).
- 2.4 ГГц — плотная среда; baseline и novelty обязательны, иначе Wi-Fi будет давать ложные срабатывания.
- Ku/K невозможны без внешнего downconverter; программная настройка центральной частоты SDR не означает приём 12–27 ГГц.
- RTL-SDR не покрывает 2.4 ГГц и не подходит для Ku/K; его поддержка ограничена GNSS/узкополосным мониторингом.

## 1.10 Ключевые архитектурные решения (ADR)

| ADR | Решение | Причина | Последствие |
|---|---|---|---|
| ADR-001 | 24 ГГц — `priority_zone` внутри K | избежать ложной непересекающейся пятой полосы | отдельный профиль/журнал, но parent = K |
| ADR-002 | `CoverageAttestation` вместо доверия `set_frequency` | center freq не доказывает приём | preflight и калибровка обязательны |
| ADR-003 | Разные baseline/пороги для каждого диапазона | шум, динамика и помеховая обстановка разные | нельзя копировать пороги между band modules |
| ADR-004 | Evidence tiers + fusion | одиночное измерение не подтверждает угрозу | сложнее, но ниже ложные подтверждения |
| ADR-005 | Retry token bucket | адаптивность без остановки | гарантированное покрытие, задержка повтора |
| ADR-006 | Simulation first-class | тестируемость без hardware | CI, воспроизводимость, ground truth |
| ADR-007 | GNU Radio — потоковый backend, NumPy/SciPy — DSP-ядро | тестируемость и переносимость | live streaming через GNU Radio/Soapy/UHD, DSP без зависимости от flowgraph |
