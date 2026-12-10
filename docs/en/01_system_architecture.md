# 1. System Architecture

> Русская версия: [01_system_architecture.md](../01_system_architecture.md)

**Status:** phase 1 (design freeze). **Scope:** passive multi-band RF threat monitoring.

## 1.1 Purpose and scope

The system sequentially scans four frequency directions:

| Direction | Band | Key feature |
|---|---|---|
| Ku-band | 12–18 GHz | external downconverter, 6 GHz of continuous spectrum |
| K-band | 18–27 GHz | external downconverter, YIG tracking, 24 GHz as a priority zone within K |
| ISM 2.4 GHz | 2400–2483.5 MHz | direct reception, dense civilian environment |
| GNSS L-band | 1160–1300 and 1550–1620 MHz | 8 windows, external GNSS receiver as the source of navigation measurements |

The system is **not** a radio-jamming tool, does not transmit signals, and does not control transmitters. "Confirmation" in this document means the level of system confidence, not legal proof and not source attribution.

## 1.2 Architecture principles

1. **Passivity by design.** `SDRDevice` has no TX methods; no TX streams are created; the HackRF/USRP is used in RX mode only; the transmit port is not connected in hardware.
2. **Band isolation.** Each band module has its own SDR parameters, calibration profile, FFT, filters, detectors, thresholds, ML model, and journal. Only contracts, the scheduler, fusion, and storage are shared.
3. **Evidence ladder.** Anomaly detection, interference detection, suspicious signal, spoofing indicators, and confirmation are distinct states with different transition rules.
4. **Verifiable coverage.** Setting the center frequency yields `TUNED_UNVERIFIED`, not confirmation that the whole band is being received. Only tiles with `VERIFIED` status enter the plan.
5. **Adaptivity without starvation.** A threat changes priorities and dwell but does not block mandatory slots and does not stop the cycle.
6. **Simulation parity.** The simulator implements the same interfaces as the hardware; the algorithms do not know where the IQ came from.
7. **Observability.** Every decision has provenance: which features, which profile, which model, which calibration, which timestamp.

## 1.3 Block diagram

![System block diagram](../diagrams/system_architecture.png)

SVG version: [system_architecture.svg](../diagrams/system_architecture.svg).

Layers:

| Layer | Components | Responsibility |
|---|---|---|
| RF front-end | antennas, limiter, LNA, BPF, downconverter, splitter, bias tee | bring the received spectrum into the SDR bandwidth and protect against overload |
| SDR abstraction | `SDRDevice`, UHD/SoapySDR/HackRF/RTL-SDR drivers, `SimulatedSDR` | unified RX interface, readback, health |
| Assurance | `CapabilityRegistry`, `CalibrationManager`, `CoverageAttestation`, `HealthMonitor` | prove that the signal chain actually receives the claimed tiles |
| Control | `ScanPlanner`, `CycleBudget`, `AcquisitionFSM`, `DSPWorkerPool` | sequential scanning, priorities, retries |
| Per-band | `KuBandModule`, `KBandModule`, `Ism24BandModule`, `GnssBandModule` | dedicated FFT, filters, detectors, ML, journal |
| Fusion | `FusionEngine`, `EventManager` | evidence aggregation, tiers, hysteresis, events |
| Data/UI | SQLite WAL, IQ snippets, PyQt6/PyQtGraph | storage, visualization, operator review |
| External | GNSS receiver UBX/NMEA/PPS | navigation measurements for GNSS spoofing |
| Simulation | `SimulatedSDR`, scenario player, simulated GNSS | tests and demos without hardware |

## 1.4 Execution flow (14 steps)

| # | Step | Component | Output |
|---|---|---|---|
| 1 | SDR initialization | `SDRDevice.open()` + `CapabilityRegistry` | open devices, declared capabilities |
| 2 | Signal-chain health check | `HealthMonitor` + preflight | `HardwareHealth`, status `VERIFIED/PARTIAL/FAILED` |
| 3 | Configuration load | `ConfigLoader` + `BandProfile` | 4 profiles + 24 GHz priority + GNSS windows |
| 4 | Sequential scan start | `ScanScheduler` | `ScanPlan` per cycle |
| 5 | IQ acquisition | `SDRDevice.read()` | `IQFrame` with fc, fs, gain, timestamp |
| 6 | FFT and PSD | `dsp.psd` | `PSDFrame` + `N_hat`, CFAR threshold |
| 7 | Spectral features | `dsp.features` | `SpectralFeatures` |
| 8 | Jamming analysis | band-specific jamming detector | `Evidence(claim=JAMMING_*)` |
| 9 | Spoofing analysis | `RFSpoofingIndicatorDetector` + `GNSSSpoofingDetector` | `Evidence(claim=SPOOFING_*)` |
| 10 | Classifier/fusion | per-band ML + `FusionEngine` | `ThreatAssessment` |
| 11 | Persistence | `EventRepository` + async writer | SQLite records, band journal |
| 12 | Rescan | `RetryPolicy` + token bucket | priority task for a segment |
| 13 | Advance to next segment | `ScanPlanner.rotate()` | next slot |
| 14 | Cycle repeat | `ScanScheduler.loop()` | a new cycle without stopping |

Steps 8 and 9 run for every band. Step 10 is a shared fusion module, but it does not replace per-band ML: each band contributes its own calibrated probabilities and features.

## 1.5 Frequency plan

### Ku, K, and 24 GHz

| Direction | Band, GHz | Width | Tile | Tiles | SDR/IF |
|---|---|---:|---:|---:|---|
| Ku | 12.0–18.0 | 6000 MHz | 40 MHz | 167 | IF 3.5 GHz, 50 Msps |
| K | 18.0–27.0 | 9000 MHz | 40 MHz | 250 | IF 3.5 GHz, 50 Msps |
| 24 GHz priority | 24.0–24.25 | 250 MHz | 40 MHz | 7 | within K, separate 50 ms dwell |

Tiles overlap by 10%: step 36 MHz, `N = ceil((W − B)/36) + 1`.
For Ku: `ceil(5960/36)+1 = 167`; for K: `ceil(8960/36)+1 = 250`.

**24 GHz is not a fifth band.** It is a `priority_zone` with `parent_band_id = k_band`. K scanning still passes through 24 GHz; the priority zone adds a separate mini-scan of 7 tiles × 50 ms on every cycle, its own profile `k24_priority_v1`, thresholds, and journal `k_24.jsonl`. This keeps the priority segment from being lost without creating the illusion of a non-overlapping band.

### ISM 2.4 GHz

| Band | Width | Tile | Tiles | Note |
|---|---:|---:|---:|---|
| 2400–2483.5 MHz | 83.5 MHz | 40 MHz | 3 | step 36 MHz; direct reception |

### GNSS L-band: 8 windows

| # | Center, MHz | Width | Signals |
|---|---:|---:|---|
| 1 | 1176.45 | 40 MHz | GPS L5, Galileo E5a, BeiDou B2a |
| 2 | 1207.14 | 40 MHz | Galileo E5b, BeiDou B2b |
| 3 | 1237.00 | 40 MHz | GPS L2, GLONASS L2 |
| 4 | 1268.52 | 40 MHz | BeiDou B3I |
| 5 | 1278.75 | 40 MHz | Galileo E6 |
| 6 | 1561.098 | 40 MHz | BeiDou B1I |
| 7 | 1575.42 | 40 MHz | GPS L1, Galileo E1, BeiDou B1C |
| 8 | 1602.00 | 40 MHz | GLONASS L1 (FDMA) |

Windows 3 and 8 combine closely spaced signals, but analysis within a window is performed by sub-band and by constellation. GNSS uses a separate external receiver; the SDR monitor and that receiver share a single antenna through a splitter (with DC decoupling).

## 1.6 Centralized control and per-band modules

`ScanScheduler` is the sole owner of the sequence. It contains no DSP logic and does not know thresholds. It receives from each `BandModule`:

- the list of segments (`Segment`);
- dwell cost;
- priority;
- indicators that a rescan is needed;
- a reference to its journal.

| Parameter | Ku | K | 24 priority | ISM 2.4 | GNSS |
|---|---|---|---|---|---|
| SDR | IF 3.5 GHz, 50 Msps | IF 3.5 GHz, 50 Msps | IF 3.5 GHz, 50 Msps | direct, 50 Msps | direct, 25/50 Msps |
| Calibration | `ku_if_v1` | `k_if_yig_v1` | `k24_if_v1` | `ism24_direct_v1` | `gnss_front_v1` |
| FFT | 4096, Blackman-Harris, 50% | 4096, Blackman-Harris, 50% | 4096, Blackman-Harris, 50% | 2048, Hann, 50% | 8192, Hann, 50% |
| Filters | BPF 12–18, image reject | YIG tracking + IF BPF | YIG + 24 GHz sub-band | BPF 2400–2500 | SAW + sub-band |
| Detector | `KuJammingDetector` | `KJammingDetector` | `K24JammingDetector` | `Ism24JammingDetector` | `GnssJammingDetector` |
| Spoofing | `RFSpoofingIndicatorDetector` | same, own profile | own profile | own profile | `GnssSpoofingDetector` |
| Pfa threshold | 1e-3 | 1e-3 | 1e-4 | 1e-2 | 1e-4 |
| ML | `ku_rf_v1` | `k_rf_v1` | `k24_rf_v1` | `ism24_rf_v1` | `gnss_rf_v1` + `gnss_nav_v1` |
| Journal | `logs/bands/ku.jsonl` | `logs/bands/k.jsonl` | `logs/bands/k_24.jsonl` | `logs/bands/ism24.jsonl` | `logs/bands/gnss.jsonl` |

These values are starting points, not universal ones. They are calibrated per site and versioned together with the model.

## 1.7 Capability verification: `CoverageAttestation`

Key invariant: **`center_freq` is not coverage**.

Tile states:

| State | Meaning | Admission to the plan |
|---|---|---|
| `UNKNOWN` | no capability data | no |
| `TUNED_UNVERIFIED` | frequency is set, readback exists, reception not verified | no |
| `VERIFIED` | readback + LO lock + noise + image + NF + rate + timestamp verified | yes |
| `PARTIAL` | some checks passed, coverage incomplete | only with the degraded flag |
| `FAILED` | signal chain not working / LO not locked / overload | no |

`CoverageAttestation` contains:

```text
band_id, tile_id, f_center, f_start, f_stop, if_center,
sdr_serial, downconverter_serial, firmware,
lo_freq, lo_locked, sample_rate_actual, bandwidth_actual,
noise_floor_dbm_hz, nf_db, image_rejection_db, p1db_dbm,
calibration_id, calibration_hash, measured_at, valid_until,
checks: {readback, noise, image, nf, rate, timestamp, saturation},
state
```

Preflight (at startup and after a signal-chain change):

1. Tune low/mid/high of each tile.
2. Read the actual frequency and sample rate from the driver, not from the config.
3. Check LO lock (if a sensor is available) and frequency stability.
4. Capture 1 s of noise: DC offset, IQ imbalance, spurs, noise floor.
5. Compare NF/image rejection against the calibration profile; in the field, use a tolerance.
6. Verify that timestamp/PPS are available and monotonic.
7. Record the attestation with a hash; only after that does the tile become `VERIFIED`.

If a tile fails verification, the system does not "pretend" to scan it: it publishes `HARDWARE_DEGRADED`/`COVERAGE_GAP` and continues with the remaining bands.

## 1.8 Operating modes

| Mode | IQ source | GNSS | Purpose |
|---|---|---|---|
| `simulation` | `SimulatedSDR` + scenario player | `SimulatedGNSSReceiver` | CI, demos, algorithm validation |
| `replay` | IQ files (SigMF/NumPy) | recorded measurements | reproducibility, incident analysis |
| `hardware` | UHD/SoapySDR/HackRF/RTL-SDR | UBX/NMEA/PPS | operations |

Every mode uses the same `ScanScheduler`, the same `BandModule`, and the same `FusionEngine`. Only the data-source adapter changes.

## 1.9 Limitations

- A single receive channel provides no bearing and does not confirm a source; spatial confirmation requires a second receiver/antenna.
- `JAMMING_CONFIRMED` is system confidence, not a legal conclusion.
- GNSS spoofing cannot be confirmed from spectrum alone: navigation measurements are required and, preferably, an independent reference source (surveyed position, IMU, holdover clock, second receiver).
- 2.4 GHz is a dense environment; baseline and novelty are mandatory, otherwise Wi-Fi will trigger false positives.
- Ku/K are impossible without an external downconverter; software tuning of the SDR center frequency does not mean receiving 12–27 GHz.
- RTL-SDR does not cover 2.4 GHz and is unsuitable for Ku/K; its support is limited to GNSS and narrowband monitoring.

## 1.10 Key architectural decisions (ADR)

| ADR | Decision | Rationale | Consequence |
|---|---|---|---|
| ADR-001 | 24 GHz is a `priority_zone` inside K | avoid a false non-overlapping fifth band | separate profile/journal, but parent = K |
| ADR-002 | `CoverageAttestation` instead of trusting `set_frequency` | center freq does not prove reception | preflight and calibration are mandatory |
| ADR-003 | Different baselines/thresholds per band | noise, dynamics, and interference environment differ | thresholds cannot be copied between band modules |
| ADR-004 | Evidence tiers + fusion | a single measurement does not confirm a threat | more complex, but fewer false confirmations |
| ADR-005 | Retry token bucket | adaptivity without stopping | guaranteed coverage, retry latency |
| ADR-006 | Simulation first-class | testability without hardware | CI, reproducibility, ground truth |
| ADR-007 | GNU Radio as the streaming backend, NumPy/SciPy as the DSP core | testability and portability | live streaming via GNU Radio/Soapy/UHD, DSP independent of the flowgraph |
