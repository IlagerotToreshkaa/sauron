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
| `swept` | ridge on the spectrogram, linear regression `f(t)`, R² ≥ 0.9, span ≥ 15% fs | swept jamming (slow, inside the band) |
| `swept` (fast / wider than band) | chirp rate from the lag-L 4th-order product, coherence ≥ 0.5, \|k\| ≥ 1 kHz/µs, plus periodic envelope or impulsive amplitude | sawtooth chirp sweeping across or beyond the recorded band |
| `pulsed` | power envelope: duty cycle < 0.85, regular edges (σ/μ < 0.4) | pulsed jamming |

**DC / LO leakage of zero-IF receivers (since 0.4.4).** HackRF, RTL-SDR and other
zero-IF receivers put a DC offset and local-oscillator leakage at 0 Hz: a spike a few
kHz wide, often more than 8 dB above the noise. It is a receiver artifact, not
jamming. Before spectral analysis the mean is subtracted (`dc_remove`, on by
default), and CW/narrowband regions inside `|f| < dc_exclude_hz` (15 kHz by default)
are not reported. A jammer wider than this zone is still detected from the bins
outside it. The size of the excluded spike is kept in `dc_spike_db` and noted in the
report. For low-IF recordings, or to watch a tone exactly at fc, set
`dc_exclude_hz` to 0. The price of the exclusion is that a pure CW sitting exactly
on fc (±15 kHz) is not reported.

**Key threshold `tone_min_total_db` (8 dB).** Spectral peaks are classified as
jamming only if their *integrated* power above the noise is ≥ 8 dB. This rejects the
comb of GPS spectral lines (the C/A code repeats every 1 ms and produces lines spaced
1 kHz apart, each of them below the noise). Without this threshold a legitimate GNSS
signal would trigger dozens of false "CW/narrowband" detections.

The jamming level used for severity is the integral one (`level_total_db`), not the
peak bin: all of a tone's energy sits in a single bin, and peak/floor overestimates it
because of processing gain.

### Swept jammer wider than the recorded band (since 0.4.4)

A sawtooth chirp whose span exceeds `fs` (e.g. 33 MHz at 0.2 MHz/µs, recorded at
8 MHz) is in the band only for `fs/|k|` (40 µs) of each period (176.8 µs). In the
recording it shows up as periodic wideband bursts across the whole band. The
spectrogram ridge does not work here because one STFT column (256 µs) holds a whole
band crossing. The Welch floor fails too: the jammer is present throughout the
record, so every PSD bin contains it and the 10th-percentile floor (−21.9 dBFS on a
real record) already includes the jammer, which hides it from S1/S2/S3.

Features (`jamming.py: _envelope_features`, `_detect_swept_wideband`):

- **Quiet floor in time** — the 10th percentile of power in ~1 µs windows (takes the
  gaps between bursts; −41 dBFS on the same record), with the burst duty cycle and
  `|z|` p90/p50 (complex Gaussian noise / Rayleigh ≈ 1.82; impulsive envelope ≫ 3).
- **Envelope periodicity** — the strongest line of the `|z|²` spectrum (> 20 Hz)
  ≥ 20 dB above the median, plus at least one harmonic ≥ 20 dB. This gives the
  period and repetition frequency.
- **Chirp rate** — 4th-order product with lag `L ≈ 1 µs`:
  `q[n] = z[n+2L]·z[n]·conj(z[n+L])²`, `arg q = 2π·k·L²/fs²`. It does not depend on
  the instantaneous frequency, and aliasing across ±fs/2 adds `2π·L ≡ 0`, so it is
  wrap-safe. The estimate is `k = arg Σq · fs²/(2πL²)` over burst samples;
  coherence `|Σq|/Σ|q|` is ≈1 for a chirp and ≈0 for noise, pulsed noise and GNSS.
  A tone has high coherence but `k ≈ 0` and is rejected by `|k| ≥ 1 kHz/µs`; the
  slow in-band sweep stays on the spectrogram path.
- Decision: coherence ≥ 0.5, `|k|` ≥ 1 kHz/µs, and (periodic envelope or p90/p50 ≥ 3).
  The report gives the rate (MHz/µs), period / PRF, the fraction of time in band,
  and the span estimate `|k|·T`. That estimate is an upper bound, since it includes
  the flyback. The sweep is flagged as wider than the band when `|k|·T > fs`. A
  wideband sweep suppresses the duplicate `cw`/`narrowband`/`broadband` findings.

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

### Acquisition under jamming (since 0.4.4)

- **Peak / second peak** (outside ±1.5 chips) ≥ `min_peak_ratio` (1.5) is required
  in addition to C/N0. Noise gives 1.0–1.3 and a real 40+ dB-Hz signal gives > 4.
  At fs = 8 MHz the noise C/N0 estimate is already ≈ 34–37 dB-Hz, so the C/N0
  threshold alone let 21 false PRNs through on a real jammed record.
- When the jamming detector confirms a jammer (S3), it is suppressed before
  correlation: `swept`/`pulsed` → time-domain blanking of ~1 µs windows more than
  10 dB above the quiet floor; `cw`/`narrowband` → spectral excision of bins more
  than 10 dB above the median. Thresholds tighten to C/N0 + 3 dB and peak ratio ≥ 2.0.
- Under confirmed jamming, single P1/P2 indicators (e.g. `doppler_cluster` from
  false acquisitions) do not count. They are reported as `indicators_unconfirmed`
  until confirmed by a power indicator (score ≥ 60).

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
