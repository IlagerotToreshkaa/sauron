# 3. Sequential scanning algorithm

> Русская версия: [03_scan_algorithm.md](../03_scan_algorithm.md)

**Status:** phase 1. The goal is an adaptive sequential sweep of the four directions that **does not stop** when a threat is detected and does not starve any band.

## 3.1 Invariants

1. **Mandatory slots.** Every cycle reserves a pass over Ku, K (including 24 GHz), 2.4 and GNSS. A threat does not cancel the mandatory slots.
2. **Retry is capped.** Retries receive no more than 20% of the cycle budget (token bucket). An empty bucket → the retry is deferred to the next cycle.
3. **24 GHz is a priority inside K.** A separate mini-scan of 7 tiles × 50 ms runs at the start of the K phase; the K sweep then still covers 24 GHz.
4. **Cycle order:** Ku → 24 priority → K → 2.4 → GNSS. This reduces 24 GHz latency without creating a fifth band.
5. **Verified coverage.** Only `VERIFIED` tiles enter the plan; `TUNED_UNVERIFIED` and `FAILED` are not disguised as normal scanning.
6. **Single owner of the sequence.** `ScanScheduler` is the only one that decides what to scan next. Detectors only propose retries.
7. **No infinite lock.** At most 3 consecutive retries per segment, then a cooldown; the cycle continues.

## 3.2 State machine

```mermaid
stateDiagram-v2
    [*] --> INIT
    INIT --> HEALTH
    HEALTH --> CONFIG
    CONFIG --> ATTEST
    ATTEST --> SCAN: VERIFIED available
    ATTEST --> DEGRADED: PARTIAL/FAILED
    DEGRADED --> SCAN: continue with VERIFIED
    SCAN --> PROCESS
    PROCESS --> DETECT
    DETECT --> FUSE
    FUSE --> STORE
    STORE --> RESCAN: retry allowed
    STORE --> NEXT: retry not needed
    RESCAN --> SCAN: priority slot
    NEXT --> SCAN: cycle not finished
    NEXT --> LOOP: cycle finished
    LOOP --> HEALTH: every Nth cycle
    LOOP --> SCAN: next cycle
    SCAN --> DEGRADED: timeout / LO unlock
    DEGRADED --> NEXT
```

| State | Action | Exit |
|---|---|---|
| `INIT` | open SDR, load drivers | `HEALTH` |
| `HEALTH` | temperature, power, LO lock, stream | `CONFIG` or `DEGRADED` |
| `CONFIG` | load per-band profiles, validate configuration | `ATTEST` |
| `ATTEST` | preflight, coverage attestation | `SCAN`/`DEGRADED` |
| `SCAN` | tune tile, capture IQ | `PROCESS` |
| `PROCESS` | DC/IQ correction, FFT/PSD, features | `DETECT` |
| `DETECT` | jamming + spoofing detectors | `FUSE` |
| `FUSE` | evidence, tier, retry request | `STORE` |
| `STORE` | SQLite + band journal | `RESCAN`/`NEXT` |
| `RESCAN` | re-capture with longer dwell | `SCAN` |
| `NEXT` | next tile/band | `SCAN`/`LOOP` |
| `DEGRADED` | skip faulty path, event | `NEXT` |

## 3.3 Data structures (contract)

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

## 3.4 Cycle construction

`ScanPlanner.build_cycle()`:

1. Takes `VERIFIED` segments from `BandModule.segments()`.
2. Adds mandatory slots in the order Ku → 24 priority → K → 2.4 → GNSS.
3. Adds priority slots:
   - 24 GHz: 7 tiles × 50 ms;
   - segments marked `ELEVATED`/`SUSPECTED` in the previous cycle;
   - GNSS, if the external receiver reported `SUSPECTED`.
4. Estimates the cost: `Σ dwell + Σ tuning_overhead`.
5. If the cost > hard limit:
   - reduces optional retries and raises the coarse mode **for optional slots only**;
   - if mandatory still does not fit, publishes `COVERAGE_GAP` and starts `DEGRADED` with an explicit list of skipped tiles.
6. Returns a `ScanPlan` with `coverage_verified` and `coverage_expected`.

## 3.5 Main loop (pseudocode)

```python
def run_forever(ctx):
    devices = init_devices(ctx.config)
    health = preflight(devices, ctx.calibrations)
    profiles = load_band_profiles(ctx.config, health)
    planner = ScanPlanner(profiles, health)
    fusion = FusionEngine(ctx.fusion_policy)
    repo = EventRepository(ctx.db)
    gnss_reader.start()          # separate thread, 5–10 Hz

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

## 3.6 Cycle budget

| Component | Time | Share |
|---|---:|---:|
| Ku: 167 × 20 ms | 3.34 s | 24% |
| 24 priority: 7 × 50 ms | 0.35 s | 2.5% |
| K: 250 × 20 ms | 5.00 s | 36% |
| 2.4: 3 × 20 ms | 0.06 s | 0.4% |
| GNSS: 8 × 100 ms | 0.80 s | 5.7% |
| Tuning/LO settle: 428 × 5 ms | 2.14 s | 15% |
| Retry reserve (20%) | 2.31 s | 16.5% |
| **Total** | **14.0 s** | **100%** |

The hard limit is 15 s. If the real SDR/retuning does not fit, the planner does not silently "squeeze" mandatory: it publishes `COVERAGE_GAP` and switches to `DEGRADED`, and also suggests changing the profile (shorter dwell, larger tile, a different SDR).

## 3.7 Priorities and the fair queue

- Mandatory slots are round-robin with equal rights; no band can be preempted by retries.
- 24 GHz is a priority zone with `weight=2`, but inside the K phase.
- GNSS gets an `IMMEDIATE` retry on `SUSPECTED`/`CONFIRMED`, because this is navigation safety.
- `DEFERRED` retries run after mandatory, within 20%.
- Weighted fair queuing applies only to optional/retry slots, not to mandatory ones.

## 3.8 Rescan policy

### Triggers

| Trigger | Class | Action |
|---|---|---|
| `S1`/`S2` jamming | `DEFERRED` | dwell ×2, one retry |
| `S3` jamming | `IMMEDIATE`/`DEFERRED` | dwell ×5, gain diversity, up to 3 attempts |
| `P1`/`P2` spoofing indicators | `DEFERRED` | dwell ×3, repeat profile |
| GNSS `SUSPECTED`/`NIS`/CUSUM | `IMMEDIATE` | 2–3 windows, synchronized with GNSS measurements |
| AGC step > 3 dB | `IMMEDIATE` | check overload/attenuator |
| LO unlock | `HEALTH` | mark path `FAILED`, no retry |
| Missed tile | `DEFERRED` | repeat in the next cycle |

### Escalation

1. **Level 1:** dwell ×5 (20 → 100 ms; GNSS 100 → 300 ms).
2. **Level 2:** gain diversity: 0, −10, +10 dB; verify that there is no saturation. If the signature disappears when gain changes non-proportionally, suspect IMD/overload rather than an external signal.
3. **Level 3:** a second antenna/polarization or a second receiver; otherwise `UNCONFIRMED`.
4. **Cooldown:** after 3 attempts — 2 cycles without retries of this segment; then normal monitoring.

### Token bucket

```text
capacity = 0.20 · cycle_budget
refill   = 0.20 · cycle_budget per cycle
cost     = dwell_ms + tuning_ms
if bucket < cost: defer to next cycle
```

This guarantees that even under a sustained threat the system spends no more than 20% on retries and keeps the sweep going.

## 3.9 Why there is no starvation

- Mandatory slots are never preempted: a retry runs only between them or after them.
- Even when the retry queue is not empty, `budget.retry_available()` caps the time.
- Once the bucket is exhausted, the retry is deferred instead of blocking the cycle.
- On `LO unlock`/`timeout` the band is marked `DEGRADED`, but the others continue.
- The scheduler tracks `missed_tiles` and `last_scanned_at`; if a band has not been scanned for > 2 cycles, it gets mandatory priority in the next cycle.

## 3.10 Failure handling

| Failure | Reaction | Data |
|---|---|---|
| SDR timeout | 1 retry, then `missed`; event `SDR_TIMEOUT` | do not write a fictitious PSD |
| LO unlock | path `FAILED`; band `DEGRADED` | `VALID=false` |
| Saturation/overflow | increase ATT, retry; if that does not help — `DEGRADED` | mark `saturated=true` |
| Queue full | drop IQ, keep metadata and the counter | `dropped_frames++` |
| DB write fail | buffer in memory, UI alert; do not block acquisition | `DB_DEGRADED` |
| PPS lost | GNSS P4 disabled; timestamps stay monotonic | `TIMEBASE_DEGRADED` |
| Calibration expired | tile `PARTIAL`; confidence ↓ | `CALIBRATION_STALE` |

## 3.11 Threads and DB

- **Acquisition thread:** only `read()` + timestamp; performs no FFT.
- **DSP workers:** FFT/PSD/features; bounded queue; on overflow drop IQ (metadata is preserved).
- **Detector/fusion:** may live in the same worker pool; per-band sequential so that state is not mixed.
- **DB writer:** a single thread, WAL, batch commits; does not block acquisition for > 5 ms.
- **GNSS reader:** separate thread, 5–10 Hz; measurement buffer with PPS timestamps.
- **UI:** the main Qt thread; receives snapshots/signals, never calls the SDR directly.

## 3.12 Algorithm metrics

| Metric | Formula/meaning | MVP target |
|---|---|---|
| `cycle_time_s` | full cycle time | ≤ 15 s |
| `coverage_pct` | VERIFIED tiles scanned / expected | ≥ 99% |
| `missed_tiles` | unscanned tiles | 0 with a healthy path |
| `retry_budget_used` | retry_ms / budget_ms | ≤ 20% |
| `retry_success_rate` | retries that confirmed/refuted | tracked |
| `detection_latency_s` | from capture to S3/P3 | ≤ 2 cycles |
| `confirmation_latency_s` | to S4/P4 | ≤ 3 cycles / ≤ 30 s GNSS |
| `queue_depth` | pending IQ/tasks | bounded |
| `db_write_ms_p95` | write latency | < 20 ms |

## 3.13 Edge cases

- **Threat across the whole band:** the retry does not try to rescan every tile in a row; it picks those with stronger evidence and does not exceed the bucket.
- **GNSS receiver lost:** SDR monitoring continues; GNSS spoofing P4 is disabled, P3 at most.
- **PPS lost:** jamming detectors keep working; time-based GNSS confirmation is forbidden.
- **Jamming and spoofing at the same time:** fusion reports both as suspected and does not pick the "convenient" option; confirmation requires separate evidence.
- **A single SDR for all bands:** LO retuning is covered by 5 ms; if it is actually longer, the planner uses the measured value, not the nominal one.
