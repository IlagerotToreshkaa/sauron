# Sauron — Multi-Band RF Threat Detection System

**Status:** phase 1 — architecture and MVP plan. The product modules are intentionally not written yet: by design the architecture, mathematical models, interfaces and acceptance criteria are fixed first.

Sauron is a **passive** system: it only receives and analyses the radio-frequency environment. It contains no jamming generation, no transmission of spoofed signals and no transmitter control. The SDR abstraction exposes no TX methods; this is checked statically and at start-up.

> Русская версия: [README.ru.md](README.ru.md)

## Phase 1 documents

| # | Document | Contents |
|---|---|---|
| 1 | [System architecture](docs/en/01_system_architecture.md) | block diagram, layers, the 14-step flow, frequency plan, 24 GHz as a priority zone |
| 2 | [Hardware architecture](docs/en/02_hardware_architecture.md) | Ku/K/2.4/GNSS chains, downconverter, equipment table, compatibility, calculations |
| 3 | [Scan algorithm](docs/en/03_scan_algorithm.md) | state machine, scheduler, cycle budget, adaptive retry without stopping |
| 4 | [Detection models](docs/en/04_detection_models.md) | PSD/CFAR, jamming, RF spoofing indicators, GNSS spoofing, fusion, metrics |

Documents 5 (software structure) and 6 (MVP plan) are planned; the package layout below already reflects the intended structure.

## Diagrams

- [System block diagram](docs/diagrams/system_architecture.png) · [SVG](docs/diagrams/system_architecture.svg)
- [Sequential cycle budget](docs/diagrams/scan_cycle.png) · [SVG](docs/diagrams/scan_cycle.svg)
- [Evidence ladder](docs/diagrams/decision_ladder.png) · [SVG](docs/diagrams/decision_ladder.svg)

![Architecture](docs/diagrams/system_architecture.png)

## Key decisions

1. **Four directions, not five.** 24 GHz is a `priority_zone` inside the K-band (18–27 GHz), with its own profile, thresholds and log, but without creating a disjoint "fifth band".
2. **A declared frequency is not a confirmed coverage.** Each tile receives a `CoverageAttestation` only after readback, LO lock check, noise check, image-channel check, NF and sample rate. The `TUNED_UNVERIFIED` state is never accepted into the scan plan as "coverage".
3. **Different thresholds for different bands.** Ku, K, 24 GHz, 2.4 GHz and GNSS each have their own baseline, Pfa, indicators, ML models and logs.
4. **Confirmation is a separate level.** Power growth → `ELEVATED_POWER`; spectrum change → `SPECTRAL_CHANGE`; a single RF indicator → `SPOOFING_INDICATORS`; `JAMMING_CONFIRMED` and `GNSS_SPOOFING_CONFIRMED` require independent evidence groups and persistence.
5. **Scanning never stops.** Rescanning is bounded by a token bucket (≤20% of the cycle budget); mandatory band slots are always reserved.
6. **Simulation Mode is first-class.** The same `SDRDevice`/`GNSSReceiver` interfaces, synthetic IQ, a scenario player and ground truth; CI and demos without hardware.

## IQ replay analyser (implemented)

The `sauron/` package plus `analyzer.py` implement an IQ-file replay analyser (docs/01 §1.8, `replay` mode): jamming detection (EW) S1/S2/S3 and GPS L1 C/A spoofing P1/P2/P3 with a fusion verdict and reports. The DSP core is pure NumPy + Pillow (no SciPy, no Matplotlib), per ADR-007. The models are described in [docs/en/04_detection_models.md](docs/en/04_detection_models.md).

### Usage

```bash
python analyzer.py list-scenarios
python analyzer.py synthesize gps_spoof --out gps_spoof.bin
python analyzer.py analyze gps_spoof.bin --gps-prns 1 2 3 4 5 6 7 8
python analyzer.py selfcheck      # C/A code generator check
python analyzer.py self-test      # 11 scenarios against ground truth
```

By default `analyze` searches all 32 PRNs; for speed pass `--gps-prns 1..8`. `synthesize` writes a sidecar JSON next to the IQ file (fs, dtype, ground truth), and `analyze` picks it up automatically, so `--fs` / `--dtype` can be omitted.

### IQ formats

Raw binary (`int8/16/32/float`, interleaved/planar, little/big endian), `.npy`, `.wav`, SigMF (`.sigmf-meta`). Compare against a clean baseline with `--baseline clean.bin`.

### Package layout

| Module | Responsibility |
|---|---|
| `sauron/core.py` | data contracts, claims, S/P tiers |
| `sauron/iq_io.py` | IQ loading |
| `sauron/dsp.py` | Welch PSD, spectrogram, statistics, peaks |
| `sauron/jamming.py` | S1/S2/S3 jamming detector |
| `sauron/gnss.py` | C/A code, acquisition, C/N0, spoofing P1–P3 |
| `sauron/fusion.py` | verdict over the evidence ladder |
| `sauron/synthesize.py` | synthetic scenarios + ground truth |
| `sauron/report.py`, `sauron/plot.py` | JSON / text / plots (Pillow) |
| `sauron/cli.py` | command-line interface |

## Next step

Live source adapters (SoapySDR/UHD) and a streaming back-end (GNU Radio) for the `simulation`/`hardware` modes, then documents 5 (software structure) and 6 (MVP acceptance criteria).

## Citation

See [CITATION.cff](CITATION.cff). Each release receives a DOI via Zenodo.
