# Sauron — passive multi-band RF threat detection

Sauron analyses recorded IQ data and reports **jamming** and **GPS L1 C/A spoofing** on an explicit evidence ladder, with a fused and reproducible verdict. It is **receive-only**: the SDR abstraction contains no transmit methods, enforced statically and at start-up.

> Русская документация — в [README.md](README.md).

## What it detects

| Domain | Level | Claim |
|---|---|---|
| Jamming (EW) | S1 | `ELEVATED_POWER` — power above the learned baseline |
| | S2 | `SPECTRAL_CHANGE` — the spectrum changes shape |
| | S3 | `JAMMING_CONFIRMED` — class known: CW, narrowband, broadband, swept, pulsed |
| GPS spoofing | P1 / P2 | `SPOOFING_INDICATORS` — one or several RF indicators |
| | P3 | `GNSS_SPOOFING_SUSPECTED` — strong combined RF evidence |

P4 (`GNSS_SPOOFING_CONFIRMED`) is deliberately unreachable from IQ alone: it requires navigation measurements and an independent reference (INS), as specified in `docs/01 §1.9`.

## Quick start

```bash
pip install numpy pillow

python analyzer.py list-scenarios
python analyzer.py synthesize gps_spoof --out gps_spoof.bin
python analyzer.py analyze gps_spoof.bin --gps-prns 1 2 3 4 5 6 7 8
python analyzer.py self-test      # 9 scenarios against ground truth
```

`analyze` picks up the sidecar JSON written by `synthesize` (sample rate, dtype, ground truth), so `--fs` / `--dtype` can be omitted.

## Input formats

Raw binary (`int8/16/32/float`, interleaved/planar, little/big endian), `.npy`, `.wav`, SigMF (`.sigmf-meta`). Compare against a clean capture with `--baseline clean.bin`.

## Package layout

| Module | Responsibility |
|---|---|
| `sauron/core.py` | data contracts, claims, S/P tiers |
| `sauron/iq_io.py` | IQ loading |
| `sauron/dsp.py` | Welch PSD, spectrogram, statistics, peaks, CFAR |
| `sauron/jamming.py` | S1/S2/S3 jamming detector |
| `sauron/gnss.py` | C/A code, acquisition, C/N0, spoofing indicators P1–P3 |
| `sauron/fusion.py` | verdict over the evidence ladder |
| `sauron/synthesize.py` | synthetic scenarios with ground truth |
| `sauron/report.py`, `sauron/plot.py` | JSON / text reports and plots (Pillow) |
| `sauron/cli.py` | command-line interface |

## Tests

`python analyzer.py self-test` runs nine synthetic scenarios (clean, five jammer types, authentic GPS, spoofed GPS, jammed GPS) and checks the verdict, severity, jammer class and PRN detection against ground truth.

## Citation

See [CITATION.cff](CITATION.cff). A DOI is issued for each release via Zenodo.
