# 4. Detection models (replay IQ analyzer)

> Русская версия: [04_detection_models.md](../04_detection_models.md)

**Status:** phase 1 — implemented in the `sauron/` package (`replay` mode, docs/01 §1.8).
Describes the mathematics implemented in `sauron/dsp.py`, `sauron/jamming.py`,
`sauron/gnss.py`, `sauron/fusion.py`. The DSP core is pure NumPy (ADR-007), no SciPy.

## 4.1 Pipeline

```text
IQ file -> iq_io (raw/npy/wav/SigMF)
        -> dsp: Welch PSD, spectrogram, statistics
        -> jamming: S1/S2/S3
        -> gnss: C/A acquisition + spoofing P1/P2/P3
        -> fusion: verdict along the evidence ladder
        -> report: plots (Pillow) + JSON + text verdict
```

Input: complex samples `x[n]`, sampling rate `fs`. The IF at which GPS sits in the
recording is `f_if` (for synthesis — 0 Hz, complex baseband).

## 4.2 Spectral estimates (dsp.py)

**Welch PSD.** Power spectral density estimate over windowed segments (Hann or
Blackman-Harris), 50% overlap:

```text
P(k) = (1 / (M · Σw² · fs)) · Σ_m |FFT{x_m · w}|²
```

Returns a centered, two-sided PSD in W/Hz. Units in the report:

| Metric | Formula | Meaning |
|---|---|---|
| `noise_floor_dbfs_hz` | `10·log10(percentile(P, 10))` | PSD per Hz (needed for the NF estimate) |
| `noise_floor_dbfs` | `10·log10(percentile(P, 10) · fs)` | integrated band power |

**Robust noise floor** — the 10th percentile of the PSD rather than the median: the
median is pulled up by wideband signal (swept/broadband), which would make weak tones
"drown" in an inflated floor.

**IQ statistics** (`iq_stats`): DC offset, I/Q imbalance, crest factor, PAPR,
kurtosis of the real/imaginary part. Kurtosis is an indicator of the jamming type:
tonal jamming yields a sub-Gaussian distribution (kurtosis < 0), pulsed jamming has
heavy tails (> 0).

**Spectrogram (STFT)** — for swept-jamming detection and visualization.

## 4.3 Jamming / EW detection (jamming.py)

The levels correspond to docs/03 §3.8:

### S1 — ELEVATED_POWER (elevated power)
The noise floor is compared against a reference:
- `baseline_psd` (clean file) → excess `elevation_db ≥ 6 dB`;
- or an absolute threshold `noise_floor_dbfs ≥ -18 dB` (calibrated to the signal chain).

### S2 — SPECTRAL_CHANGE (spectral change)
Mean absolute PSD difference from the baseline, in dB. Threshold 3 dB. Works for
wideband changes; narrow tones produce only a small mean shift and are caught by S3.

### S3 — JAMMING_CONFIRMED (classified jamming)

| Type | Method | Indicator |
|---|---|---|
| `cw` | spectral region above the floor, width ≤ 12 bins | single tone |
| `narrowband` | region wider than 12 bins | narrowband jamming |
| `broadband` | elevation + flat spectrum (floor std < 3 dB) | noise barrage |
| `swept` | ridge on the spectrogram, linear regression `f(t)`, R² ≥ 0.9, span ≥ 15% fs | swept jamming |
| `pulsed` | power envelope: duty cycle < 0.85, regular edges (σ/μ < 0.4) | pulsed jamming |

**Key threshold `tone_min_total_db` (8 dB).** Spectral peaks are classified as
jamming only if their *integrated* power above the noise is ≥ 8 dB. This rejects the
comb of GPS spectral lines (the C/A code repeats every 1 ms and produces lines spaced
1 kHz apart, each of them below the noise). Without this threshold a legitimate GNSS
signal would trigger dozens of false "CW/narrowband" detections.

The jamming level used for severity is the integral one (`level_total_db`), not the
peak bin: all of a tone's energy sits in a single bin, and peak/floor overestimates it
because of processing gain.

## 4.4 GNSS detector and spoofing (gnss.py)

### GPS L1 C/A code
Gold code PRN 1–32, LFSRs G1 (polynomial `1 + X³ + X¹⁰`) and G2
(`1 + X² + X³ + X⁶ + X⁸ + X⁹ + X¹⁰`), G2 phase selectors per IS-GPS-200 Table 3-I.
Self-check against the first 10 chips of each PRN (octal table) and against
autocorrelation properties (peak 1023, side lobes {−1, +63, −65}): `analyzer.py selfcheck`.

### Acquisition (FFT, no SciPy)
Circular correlation of the received signal with a local code replica over code phase
and Doppler:

```text
r_k = IFFT( FFT{x_m · e^{-j2π(f_if + f_d)t}} · conj(FFT{code}) )
```

- coarse Doppler search (500 Hz step, ±5 kHz) — shared across all PRNs
  (the forward FFT is computed once per (f_d, m) and reused);
- refinement (50 Hz step) — for promising PRNs only;
- non-coherent accumulation of |r|² over 20 ms (robust to navigation-data sign flips);
- code phase — parabolic interpolation of the peak.

### C/N0 estimation
```text
C/N0 = (R − 1) / T_coh,   R = peak / noise_ref,   T_coh = 1 ms
```

`noise_ref` is the **10th percentile** of the off-peak correlation (not the mean). For a
strong signal the mean is pulled up by the autocorrelation side lobes of the code
(±63/1023 ≈ −24 dB), which biases C/N0 low; the 10th percentile leans on thermal noise
and stays unbiased.

### Cross-correlation suppression
A strong signal "leaks" into other PRN channels (cross-correlation of Gold codes). A
peak lying more than `cross_corr_guard_db` (10 dB) below the maximum is marked as an
artifact and is not counted as a detection. Example: spoofing at 8×66 dB-Hz → 24 "false"
PRNs at 49–51 dB-Hz are filtered out, the 8 real ones remain.

### Spoofing indicators (P1/P2/P3)

| Indicator | Weight | Logic |
|---|---:|---|
| `doppler_cluster` | 50 | ≥ 3 PRNs with Doppler within a 50 Hz window — a single transmitter (real satellites spread ±4 kHz) |
| `high_cn0` | 20 | C/N0 ≥ 60 dB-Hz (real signal 35–50) |
| `many_strong` | 20 | ≥ 4 PRNs with C/N0 ≥ 55 dB-Hz at the same time |

Total score `spoof_score` 0–100:

```text
P1/P2  SPOOFING_INDICATORS  — indicators present
P3     GNSS_SPOOFING_SUSPECTED — score ≥ 60
P4     GNSS_SPOOFING_CONFIRMED — NOT reachable from a single IQ file
```

**Important (docs/01 §1.9):** P4 requires navigation measurements from an external
receiver and an independent reference (position, IMU, holdover clock, second antenna).
From a single IQ the maximum is P3 SUSPECTED; this is stated explicitly in the verdict.

## 4.5 Fusion and verdict (fusion.py)

| Situation | Verdict | Severity |
|---|---|---|
| no findings | `CLEAR` | none |
| S1/S2 only | `ELEVATED_POWER` / `SPECTRAL_CHANGE` | low |
| S3 jamming | `JAMMING` | medium/high (cw/narrowband — by level; broadband/swept/pulsed — high) |
| P1/P2 | `SPOOFING_INDICATORS` | low/medium |
| P3 | `GNSS_SPOOFING_SUSPECTED` | high |
| S3 + P3 | `JAMMING+GNSS_SPOOFING_SUSPECTED` | critical |

Every claim is an `Evidence{claim, confidence, details, source}` with provenance
(docs/01 §1.2 principle 7).

## 4.6 Thresholds (config.example.json)

All thresholds are versioned and calibrated per site; the values below are starting
points for synthetic scenarios at `fs = 5 MHz`, noise floor ≈ −31 dBFS.

| Parameter | Value | Purpose |
|---|---:|---|
| `jamming.tone_min_db` | 8 dB | peak above the floor (primary threshold) |
| `jamming.tone_min_total_db` | 8 dB | integral threshold (rejects GNSS lines) |
| `jamming.elevated_threshold_dbfs` | −18 dB | S1 without a baseline |
| `gnss.cn0_min_detect` | 35 dB-Hz | detection threshold (false-peak cutoff) |
| `gnss.cn0_high_db` | 60 dB-Hz | excessive-power indicator |
| `gnss.strong_cn0_db` | 55 dB-Hz | "strong" PRN threshold for many_strong |
| `gnss.cross_corr_guard_db` | 10 dB | cross-correlation suppression |

## 4.7 Limitations

- A single receive channel gives no bearing and does not confirm the source (docs/01 §1.9).
- C/N0 is an estimate, not a calibrated measurement; accuracy is ±1–2 dB for weak
  signals and degrades with many strong signals (cross-correlation).
- Strong jamming in the GNSS band degrades acquisition (physically correct):
  individual PRN Doppler/phase estimates may be unreliable under barrage.
- Absolute levels (dBFS → dBm/Hz) require signal-chain calibration; without it only
  relative detection works (peak/floor, baseline excess).
