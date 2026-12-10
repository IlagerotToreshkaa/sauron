# 3. Алгоритм последовательного сканирования

> English version: [docs/en/03_scan_algorithm.md](en/03_scan_algorithm.md)

**Статус:** фаза 1. Цель — адаптивный последовательный обход четырёх направлений, который **не останавливается** при обнаружении угрозы и не голодает ни один диапазон.

## 3.1 Инварианты

1. **Mandatory-слоты.** Каждый цикл резервирует проход по Ku, K (включая 24 ГГц), 2.4 и GNSS. Угроза не отменяет обязательные слоты.
2. **Retry ограничен.** Повторы получают не более 20% бюджета цикла (token bucket). Пустой bucket → перенос повтора на следующий цикл.
3. **24 ГГц — приоритет внутри K.** Отдельный мини-скан 7 плиток × 50 мс идёт в начале K-фазы; K-обход затем всё равно проходит через 24 ГГц.
4. **Порядок цикла:** Ku → 24 priority → K → 2.4 → GNSS. Это уменьшает latency 24 ГГц, не создавая пятого диапазона.
5. **Проверенное покрытие.** В план попадают только `VERIFIED` плитки; `TUNED_UNVERIFIED` и `FAILED` не маскируются под нормальное сканирование.
6. **Один владелец последовательности.** `ScanScheduler` — единственный, кто решает, что сканировать дальше. Детекторы только предлагают retry.
7. **Без бесконечного locк-а.** Максимум 3 последовательных retry на сегмент, затем cooldown; цикл продолжается.

## 3.2 State machine

```mermaid
stateDiagram-v2
    [*] --> INIT
    INIT --> HEALTH
    HEALTH --> CONFIG
    CONFIG --> ATTEST
    ATTEST --> SCAN: есть VERIFIED
    ATTEST --> DEGRADED: PARTIAL/FAILED
    DEGRADED --> SCAN: продолжить VERIFIED
    SCAN --> PROCESS
    PROCESS --> DETECT
    DETECT --> FUSE
    FUSE --> STORE
    STORE --> RESCAN: retry разрешён
    STORE --> NEXT: retry не нужен
    RESCAN --> SCAN: приоритетный слот
    NEXT --> SCAN: цикл не завершён
    NEXT --> LOOP: цикл завершён
    LOOP --> HEALTH: каждый N-й цикл
    LOOP --> SCAN: следующий цикл
    SCAN --> DEGRADED: timeout / LO unlock
    DEGRADED --> NEXT
```

| Состояние | Действие | Выход |
|---|---|---|
| `INIT` | открыть SDR, загрузить драйверы | `HEALTH` |
| `HEALTH` | температура, питание, LO lock, поток | `CONFIG` или `DEGRADED` |
| `CONFIG` | загрузить per-band профили, проверить схему | `ATTEST` |
| `ATTEST` | preflight, coverage attestation | `SCAN`/`DEGRADED` |
| `SCAN` | настроить плитку, захватить IQ | `PROCESS` |
| `PROCESS` | DC/IQ correction, FFT/PSD, features | `DETECT` |
| `DETECT` | jamming + spoofing detectors | `FUSE` |
| `FUSE` | evidence, tier, retry request | `STORE` |
| `STORE` | SQLite + band journal | `RESCAN`/`NEXT` |
| `RESCAN` | повторный захват с большим dwell | `SCAN` |
| `NEXT` | следующая плитка/диапазон | `SCAN`/`LOOP` |
| `DEGRADED` | пропуск неисправного тракта, событие | `NEXT` |

## 3.3 Структуры данных (контракт)

```text
Segment:
  segment_id, band_id, tile_id
  rf_start_hz, rf_stop_hz, rf_center_hz
  if_center_hz, sample_rate_hz, bandwidth_hz
  lo_freq_hz
  dwell_ms, gain_db, attenuation_db
  profile_id, calibration_id
  attestation_state

ScanSlot:
  slot_id, segment, kind: MANDATORY | PRIORITY | RETRY | HEALTH
  priority: int, cost_ms, attempt, reason

ScanPlan:
  cycle_id, slots[], mandatory_count, retry_budget_ms
  coverage_expected, coverage_verified

CycleBudget:
  total_ms, hard_limit_ms
  retry_fraction=0.20
  spent_ms, retry_spent_ms
  can_spend(cost_ms), retry_available()

RetryRequest:
  segment_id, reason, class: IMMEDIATE | DEFERRED
  requested_dwell_ms, max_attempts, created_at
```

## 3.4 Построение цикла

`ScanPlanner.build_cycle()`:

1. Берёт `VERIFIED` сегменты из `BandModule.segments()`.
2. Добавляет mandatory-слоты в порядке Ku → 24 priority → K → 2.4 → GNSS.
3. Добавляет priority-слоты:
   - 24 ГГц: 7 плиток × 50 мс;
   - сегменты, помеченные `ELEVATED`/`SUSPECTED` в прошлом цикле;
   - GNSS, если внешний приёмник дал `SUSPECTED`.
4. Оценивает стоимость: `Σ dwell + Σ tuning_overhead`.
5. Если стоимость > hard limit:
   - уменьшает optional retry и повышает coarse-режим **только для необязательных** слотов;
   - если mandatory всё равно не влезает, публикует `COVERAGE_GAP` и запускает `DEGRADED` с явным списком пропущенных плиток.
6. Возвращает `ScanPlan` с `coverage_verified` и `coverage_expected`.

## 3.5 Основной цикл (псевдокод)

```python
def run_forever(ctx):
    devices = init_devices(ctx.config)
    health = preflight(devices, ctx.calibrations)
    profiles = load_band_profiles(ctx.config, health)
    planner = ScanPlanner(profiles, health)
    fusion = FusionEngine(ctx.fusion_policy)
    repo = EventRepository(ctx.db)
    gnss_reader.start()          # отдельный поток, 5–10 Гц

    while not ctx.stop_requested:
        plan = planner.build_cycle()
        budget = CycleBudget(total_ms=15_000, retry_fraction=0.20)

        for slot in plan.mandatory:
            if budget.hard_exhausted():
                planner.mark_overrun(plan, "hard budget")
                break
            result = execute_slot(slot, budget, fusion, repo)
            if result.retry_request:
                planner.enqueue_retry(result.retry_request)

            # immediate retry only between slots, never preempts mandatory
            while (planner.has_immediate_retry()
                   and budget.retry_available()):
                retry = planner.pop_immediate_retry()
                execute_slot(retry, budget, fusion, repo)

        # deferred retries consume only the reserved fraction
        while planner.has_deferred_retry() and budget.retry_available():
            retry = planner.pop_deferred_retry()
            execute_slot(retry, budget, fusion, repo)

        planner.finish_cycle()
        repo.write_cycle_summary(plan, budget, planner.coverage())
        maybe_full_health_check(planner.cycle_index)
```

`execute_slot()`:

```python
def execute_slot(slot, budget, fusion, repo):
    if not budget.can_spend(slot.cost_ms):
        return SlotResult.deferred(slot)

    try:
        frame = slot.segment.sdr.read(
            center_hz=slot.segment.rf_center_hz,
            sample_rate_hz=slot.segment.sample_rate_hz,
            bandwidth_hz=slot.segment.bandwidth_hz,
            gain_db=slot.segment.gain_db,
            samples=slot.dwell_ms * slot.segment.sample_rate_hz / 1000,
        )
    except SDRTimeout as exc:
        return handle_timeout(slot, exc)

    psd = psd_estimator.compute(frame, slot.segment.profile.fft)
    feats = feature_extractor.compute(psd, slot.segment.profile.features)
    evidences = band_modules[slot.band_id].detect(frame, psd, feats)
    assessment = fusion.ingest(evidences, frame.meta)
    repo.save(frame.meta, psd.summary, feats, evidences, assessment)

    if assessment.requests_retry:
        return SlotResult.retry(slot, assessment.retry_request)
    return SlotResult.ok(slot)
```

## 3.6 Бюджет цикла

| Компонент | Время | Доля |
|---|---:|---:|
| Ku: 167 × 20 мс | 3.34 с | 24% |
| 24 priority: 7 × 50 мс | 0.35 с | 2.5% |
| K: 250 × 20 мс | 5.00 с | 36% |
| 2.4: 3 × 20 мс | 0.06 с | 0.4% |
| GNSS: 8 × 100 мс | 0.80 с | 5.7% |
| Tuning/LO settle: 428 × 5 мс | 2.14 с | 15% |
| Retry reserve (20%) | 2.31 с | 16.5% |
| **Итого** | **14.0 с** | **100%** |

Жёсткий предел — 15 с. Если реальный SDR/перестройка не укладываются, planner не «сжимает» mandatory молча: он публикует `COVERAGE_GAP` и переходит в `DEGRADED`, а также предлагает изменить профиль (меньше dwell, крупнее плитка, другой SDR).

## 3.7 Приоритеты и честная очередь

- Mandatory-слоты — round-robin, равные права; ни один диапазон не может быть вытеснен повторами.
- 24 ГГц — priority zone с `weight=2`, но внутри K-фазы.
- GNSS — `IMMEDIATE` retry при `SUSPECTED`/`CONFIRMED`, потому что это навигационная безопасность.
- `DEFERRED` retry — после mandatory, в пределах 20%.
- Weighted fair queuing применяется только к optional/retry, не к mandatory.

## 3.8 Политика повторного сканирования

### Триггеры

| Триггер | Класс | Действие |
|---|---|---|
| `S1`/`S2` jamming | `DEFERRED` | dwell ×2, один повтор |
| `S3` jamming | `IMMEDIATE`/`DEFERRED` | dwell ×5, gain diversity, до 3 попыток |
| `P1`/`P2` spoofing indicators | `DEFERRED` | dwell ×3, повторить профиль |
| GNSS `SUSPECTED`/`NIS`/CUSUM | `IMMEDIATE` | 2–3 окна, синхронно с GNSS-измерениями |
| AGC step > 3 дБ | `IMMEDIATE` | проверить перегрузку/attenuator |
| LO unlock | `HEALTH` | пометить тракт `FAILED`, не retry |
| Пропущенная плитка | `DEFERRED` | повторить в следующем цикле |

### Эскалация

1. **Уровень 1:** dwell ×5 (20 → 100 мс; GNSS 100 → 300 мс).
2. **Уровень 2:** gain diversity: 0, −10, +10 дБ; проверить, что нет saturation. Если признак исчезает при изменении gain непропорционально — подозрение на IMD/перегрузку, не на внешний сигнал.
3. **Уровень 3:** вторая антенна/поляризация или второй приёмник; иначе `UNCONFIRMED`.
4. **Cooldown:** после 3 попыток — 2 цикла без повторов этого сегмента; затем обычный мониторинг.

### Token bucket

```text
capacity = 0.20 · cycle_budget
refill   = 0.20 · cycle_budget per cycle
cost     = dwell_ms + tuning_ms
if bucket < cost: defer to next cycle
```

Это гарантирует: даже при постоянной угрозе система тратит на повторы не более 20% и продолжает обход.

## 3.9 Почему нет голодания

- Mandatory-слоты не вытесняются: retry выполняется только между ними или после них.
- Даже если retry-очередь не пуста, `budget.retry_available()` ограничивает время.
- При исчерпании bucket повтор переносится, а не блокирует цикл.
- При `LO unlock`/`timeout` диапазон помечается `DEGRADED`, но остальные продолжаются.
- Планировщик ведёт `missed_tiles` и `last_scanned_at`; если диапазон не сканировался > 2 циклов, он получает mandatory-приоритет в следующем цикле.

## 3.10 Обработка сбоев

| Сбой | Реакция | Данные |
|---|---|---|
| SDR timeout | 1 повтор, затем `missed`; событие `SDR_TIMEOUT` | не писать фиктивный PSD |
| LO unlock | тракт `FAILED`; диапазон `DEGRADED` | `VALID=false` |
| Saturation/overflow | увеличить ATT, повторить; если не помогает — `DEGRADED` | пометить `saturated=true` |
| Queue full | drop IQ, сохранить метаданные и счётчик | `dropped_frames++` |
| DB write fail | буфер в памяти, UI alert; acquisition не блокировать | `DB_DEGRADED` |
| PPS потерян | GNSS P4 запрещён; timestamps монотонны | `TIMEBASE_DEGRADED` |
| Калибровка просрочена | плитка `PARTIAL`; confidence ↓ | `CALIBRATION_STALE` |

## 3.11 Потоки и БД

- **Acquisition thread:** только `read()` + timestamp; не делает FFT.
- **DSP workers:** FFT/PSD/features; bounded queue; при переполнении drop IQ (метаданные сохраняются).
- **Detector/fusion:** может быть в том же worker pool; per-band последовательно, чтобы не смешивать состояние.
- **DB writer:** один поток, WAL, batch commits; не блокирует acquisition > 5 мс.
- **GNSS reader:** отдельный поток, 5–10 Гц; буфер измерений с PPS-метками.
- **UI:** главный Qt-поток; получает snapshot/сигналы, не вызывает SDR напрямую.

## 3.12 Метрики алгоритма

| Метрика | Формула/смысл | Цель MVP |
|---|---|---|
| `cycle_time_s` | время полного цикла | ≤ 15 с |
| `coverage_pct` | VERIFIED tiles scanned / expected | ≥ 99% |
| `missed_tiles` | несканированные плитки | 0 при здоровом тракте |
| `retry_budget_used` | retry_ms / budget_ms | ≤ 20% |
| `retry_success_rate` | retries, подтвердившие/опровергшие | tracked |
| `detection_latency_s` | от захвата до S3/P3 | ≤ 2 цикла |
| `confirmation_latency_s` | до S4/P4 | ≤ 3 циклов / ≤ 30 с GNSS |
| `queue_depth` | ожидающие IQ/задачи | bounded |
| `db_write_ms_p95` | задержка записи | < 20 мс |

## 3.13 Граничные случаи

- **Угроза на всей полосе:** retry не пытается пересканировать каждую плитку подряд; он выбирает те, где evidence сильнее, и не превышает bucket.
- **Пропал GNSS-приёмник:** SDR-мониторинг продолжается; GNSS spoofing P4 запрещён, P3 максимум.
- **Пропал PPS:** jamming-детекторы работают; GNSS-подтверждение по времени запрещено.
- **Одновременно jamming и spoofing:** fusion выдаёт оба suspected, не выбирает «удобный» вариант; confirmation требует раздельных evidence.
- **Один SDR на все диапазоны:** перестройка LO входит в 5 мс; если фактически больше, planner учитывает измеренное значение, а не номинальное.
