# 2. Hardware Architecture

> Русская версия: [02_hardware_architecture.md](../02_hardware_architecture.md)

**Status:** phase 1. All signal chains are **receive-only**. SDR transmit ports are not used, no TX streams are created, and no output stages are connected.

## 2.1 General rules

1. **Passivity.** The system contains no transmitter, power amplifier, jammer, or modulator. The test generator is used only in a shielded laboratory for receive signal chain calibration and is not part of the system.
2. **Input protection.** Every RF input has a limiter, DC block, and step attenuator. The antenna is never connected directly to the SDR.
3. **Single time base.** The SDR and the GNSS receiver receive 10 MHz and PPS from a common GPSDO/OCXO. Without a common reference, GNSS spoofing confirmation is downgraded to `SUSPECTED`.
4. **Separate calibrations.** Ku, K, 24 GHz, 2.4 GHz, and GNSS have different profiles: gain/frequency response, NF, image rejection, P1dB, LO phase noise.
5. **Verify, do not trust.** `set_frequency()` is a request. The actual frequency is read back; coverage is confirmed by a `CoverageAttestation` (see §2.11).

## 2.2 Ku-band: 12–18 GHz

### Signal chain

```text
Antenna 12–18 GHz
  → limiter + DC block
  → LNA (NF < 2 dB, gain 20–30 dB)
  → BPF 12–18 GHz (out-of-band rejection, image rejection)
  → step attenuator 0–31 dB
  → downconverter: LO 8.5–14.5 GHz, IF 3.5 GHz
  → IF BPF 3.5 ± 20 MHz
  → SDR RX: 40 MHz IBW, 50 Msps
```

### Frequency plan

- `f_IF = 3.5 GHz`.
- Low-side LO: `f_LO = f_RF − 3.5 GHz` → 8.5–14.5 GHz.
- Image frequency: `f_IM = f_RF − 7 GHz` → 5–11 GHz, **outside** 12–18 GHz.
- Alternative: high-side LO `f_LO = f_RF + 3.5` → 15.5–21.5 GHz, image 19–25 GHz, also outside the band.
- Low-side is chosen: smaller LO range, simpler synthesizer.

A fixed 12–18 GHz BPF plus an image-reject mixer provide ≥ 40 dB of image rejection. For Ku this is a sufficient minimum; for K it is not (see §2.3).

### Key parameters

| Parameter | Target | Verification |
|---|---|---|
| RF | 12–18 GHz | per-tile calibration |
| IF | 3.5 GHz | LO readback, analyzer |
| IBW | 40 MHz | sample rate 50 Msps, filter |
| Conversion gain | 15–25 dB | power measurement |
| Signal chain NF | < 4 dB (with LNA < 3 dB) | Y-factor / noise source |
| Image rejection | ≥ 40 dB | tone at the image frequency |
| Input P1dB | ≥ −10 dBm with ATT | two-tone test |
| LO phase noise | < −90 dBc/Hz @ 10 kHz | phase noise analyzer |
| LO switching | < 5 ms | retune timing |
| LO leakage | < −60 dBm at the RF input | analyzer |

## 2.3 K-band: 18–27 GHz and 24 GHz priority

### Signal chain

```text
Antenna 18–27 GHz
  → limiter + DC block
  → LNA (NF < 2.5 dB)
  → YIG-tracking preselector 18–27 GHz (or bank-switched BPF)
  → step attenuator
  → downconverter: LO 14.5–23.5 GHz, IF 3.5 GHz
  → IF BPF 3.5 ± 20 MHz
  → SDR RX: 40 MHz IBW, 50 Msps
```

### Why K is harder than Ku

With `f_IF = 3.5 GHz` and a low-side LO:

- `f_LO = f_RF − 3.5` → 14.5–23.5 GHz;
- `f_IM = f_RF − 7` → 11–20 GHz.

The image band **overlaps** the K-band at 18–20 GHz. A fixed 18–27 GHz BPF cannot distinguish a 19 GHz signal from the image of a 26 GHz signal. That is why a **tracking preselector** is mandatory (YIG or a switched filter bank); it moves together with the RF tile and suppresses the image by ≥ 45 dB. A high-side LO (`f_LO = f_RF + 3.5`, image 25–34 GHz) also overlaps K at 25–27 GHz and does not remove the need for the preselector.

### 24 GHz

- 24.0–24.25 GHz is a **subset** of the K-band, not a separate band.
- Low-side LO for 24.125 GHz: `f_LO = 20.625 GHz`, image 17.125 GHz — outside K, suppressed by the preselector.
- In the scanner: `priority_zone` with parent `k_band`, 7 tiles × 50 ms per cycle, profile `k24_priority_v1`, separate log.
- The K scan passes through 24 GHz anyway; the priority zone only increases dwell and changes the thresholds.

### Key parameters

| Parameter | Target | Verification |
|---|---|---|
| RF | 18–27 GHz | calibration |
| IF | 3.5 GHz | readback |
| IBW | 40 MHz | 50 Msps |
| YIG tuning | 18–27 GHz, synchronous with LO | tracking error < 1% |
| Image rejection | ≥ 45 dB | tone at the image frequency |
| Signal chain NF | < 4.5 dB | noise source |
| Conversion gain | 15–25 dB | power meter |
| LO phase noise | < −90 dBc/Hz @ 10 kHz | analyzer |
| LO switching | < 5 ms | timing |

## 2.4 ISM 2.4 GHz: 2400–2483.5 MHz

### Signal chain

```text
Antenna 2.4 GHz
  → limiter + DC block
  → BPF 2400–2500 MHz
  → LNA (NF < 1.5 dB, gain 15–25 dB)
  → step attenuator 0–31 dB
  → SDR RX direct: 40 MHz IBW, 50 Msps
```

- 83.5 MHz does not fit into a single 40 MHz tile: 3 tiles with 10% overlap are needed.
- Wi-Fi and Bluetooth create high levels; the attenuator and BPF are mandatory.
- The baseline must account for the diurnal Wi-Fi profile; otherwise the detector will treat ordinary traffic as an anomaly.

### Key parameters

| Parameter | Target |
|---|---|
| RF | 2400–2483.5 MHz |
| IBW | 40 MHz |
| NF | < 2.5 dB |
| Input P1dB | ≥ 0 dBm with ATT |
| Attenuator | 0–31 dB, 1 dB step |
| Filter rejection | ≥ 40 dB outside 2400–2500 MHz |

## 2.5 GNSS L-band

### Two subsystems

1. **External GNSS receiver** — navigation measurements (PVT, C/N0, SAT, PPS, RAIM, RAWX where available).
2. **SDR GNSS monitor** — RF environment in 8 windows.

Both subsystems share one active antenna through a splitter. The antenna is powered through a bias tee; a DC block is placed at the SDR input.

```text
Active multi-band antenna (L1/L2/L5, gain 30–40 dB, NF < 2 dB)
  → limiter
  → 2-way splitter (DC pass to the antenna)
      ├→ GNSS receiver: UBX/NMEA/PPS
      └→ DC block → BPF/LNA 1160–1300 MHz → SDR RX
                    BPF/LNA 1550–1620 MHz → SDR RX
```

### The 8 windows of the SDR monitor

| # | Center | Width | Signals |
|---|---:|---:|---|
| 1 | 1176.45 MHz | 40 MHz | GPS L5, Galileo E5a, BeiDou B2a |
| 2 | 1207.14 MHz | 40 MHz | Galileo E5b, BeiDou B2b |
| 3 | 1237.00 MHz | 40 MHz | GPS L2, GLONASS L2 |
| 4 | 1268.52 MHz | 40 MHz | BeiDou B3I |
| 5 | 1278.75 MHz | 40 MHz | Galileo E6 |
| 6 | 1561.098 MHz | 40 MHz | BeiDou B1I |
| 7 | 1575.42 MHz | 40 MHz | GPS L1, Galileo E1, BeiDou B1C |
| 8 | 1602.00 MHz | 40 MHz | GLONASS L1 |

### Specifics

- GNSS signals are very weak (around −130 dBm); NF is critical.
- Strong out-of-band signals (cellular, Wi-Fi, radars) can overload the input; SAW filters and an attenuator are needed.
- The antenna must be multi-band; for E6/B3 a separate antenna/filter may be required.
- A common 10 MHz/PPS reference is mandatory for aligning SDR and receiver time.
- The receiver is a source of measurements, **not a ground truth**: it can be spoofed too.

## 2.6 Equipment table

| Node | Example / class | Key characteristics | Role | Limitations and what to verify |
|---|---|---|---|---|
| SDR (main) | Ettus USRP B210 | 70 MHz–6 GHz; up to 56 MHz IBW; 12 bit; up to 61.44 Msps; 2 RX; USB 3.0; external 10 MHz/PPS | 2.4, GNSS, IF 3.5 GHz for Ku/K | 56 MHz < 83.5 MHz; 2.4 needs 3 tiles of 40 MHz; measure NF/DR |
| SDR (high-end) | Ettus X310 + UBX-160 | 10 MHz–6 GHz; 160 MHz IBW; 14 bit; up to 200 Msps; 10/40 GbE | high DR, GNSS/2.4 in a single tile | price; requires a fast host; check for overheating |
| SDR (portable) | HackRF One | 1 MHz–6 GHz; 8 bit; 2–20 Msps; half-duplex; external clock in/out | portable monitoring, IF 3.5 GHz | 8 bit and 20 Msps are insufficient for a full Ku/K cycle ≤15 s; do not use TX |
| SDR (low-cost) | RTL-SDR Blog V3 | 24 MHz–1.766 GHz; 8 bit; 2.4 Msps; TCXO < 1 ppm; bias tee 4.5 V | GNSS monitoring of individual bands | **does not cover 2.4 GHz**; unsuitable for Ku/K; 2.4 Msps means narrowband mode |
| SDR abstraction | SoapySDR | driver layer for HackRF/RTL/USRP | unification | not hardware; depends on modules and version |
| Ku downconverter | custom / lab module | RF 12–18; IF 3.5; LO 8.5–14.5; IBW 40 MHz; NF < 4 dB; image ≥ 40 dB | translates Ku into the SDR band | check LO leakage, spurs, P1dB, phase noise |
| K downconverter | custom / lab module | RF 18–27; IF 3.5; LO 14.5–23.5; IBW 40 MHz; YIG tracking; NF < 4.5 dB; image ≥ 45 dB | translates K into the SDR band | YIG/tracking error, image at the 18–20/25–27 edges |
| LO synthesizer | ADF4371 (candidate) | 62.5 MHz–32 GHz; integrated PLL/VCO | LO for Ku/K | check phase noise, lock time, spurs; not the only option |
| Ku antenna | wideband horn | 12–18 GHz; gain 15–20 dBi; VSWR < 2 | Ku reception | polarization; dimensions; sidelobes |
| K antenna | horn/lens | 18–27 GHz; gain 18–22 dBi | K reception | 24 GHz included; check VSWR |
| 2.4 antenna | omni/directional | 2400–2500 MHz; 2–5 dBi | ISM reception | vertical polarization; proximity to Wi-Fi |
| GNSS antenna | active multi-band | L1/L2/L5; gain 30–40 dB; NF < 2 dB; bias tee 3.3–5 V | GNSS RF + receiver | cable imbalance; DC isolation; intermodulation |
| GNSS receiver | u-blox ZED-F9P | GPS/GLONASS/Galileo/BeiDou; L1/L2; UBX/NMEA; PPS; RAWX | navigation measurements | not a reference; check firmware and update rate |
| Reference | GPSDO/OCXO + distribution | 10 MHz + PPS; Allan < 1e-11 @ 1 s | common time base | without it GNSS P4 is prohibited |
| Limiter | PIN-diode | threshold +10 dBm; insertion loss < 1 dB | LNA protection | check recovery behavior |
| Step attenuator | 0–31 dB, 1 dB | power handling; repeatability | overload protection | calibrate every step |
| Splitter | 2-way, DC pass | insertion loss 3.5 dB; isolation > 20 dB | antenna → receiver + SDR | DC block at the SDR; check bias tee |
| Host | 8-core CPU, 32 GB RAM, 1 TB SSD, USB 3 | Windows/Linux | DSP, UI, DB | GPU optional |
| Lab calibration | generator up to 27 GHz, analyzer, power meter, noise source | laboratory only | signal chain calibration | not part of the operational kit |

## 2.7 SDR compatibility with the bands

| SDR | Ku/K via IF 3.5 GHz | 2.4 GHz direct | GNSS L-band | IBW | Resolution | Verdict |
|---|---|---|---|---|---|---|
| USRP B210 | yes, 40 MHz tiles | yes, 3 tiles | yes, 8 windows | 56 MHz | 12 bit | recommended for the MVP |
| USRP X310 + UBX-160 | yes | yes, 1 tile | yes, 8 windows | 160 MHz | 14 bit | high-end, high DR |
| HackRF One | yes, but 8 bit / 20 Msps | yes, ~6 tiles of 16 MHz | limited | 20 Msps | 8 bit | portable, not for a full cycle |
| RTL-SDR V3 | **no** (max 1.766 GHz; IF 3.5 outside the range) | **no** | partial, 2.4 Msps | 2.4 Msps | 8 bit | GNSS/narrowband monitoring only |
| SoapySDR | depends on the hardware | depends | depends | — | — | driver layer |
| SimulatedSDR | yes | yes | yes | configurable | float32 | CI/demo |

**Important:** the RTL-SDR does not cover 2.4 GHz. Its support in the project covers GNSS bands within 1.766 GHz and narrowband scenarios, but not the main 2.4 signal chain and not Ku/K.

## 2.8 Tile count and timing calculation

For bandwidth `W`, tiles `B`, and 10% overlap:

```text
step = 0.9 · B
N = 1, if W ≤ B
N = ceil((W − B) / step) + 1, otherwise
```

| Band | W | B | N | Dwell | Time |
|---|---:|---:|---:|---:|---:|
| Ku | 6000 MHz | 40 MHz | 167 | 20 ms | 3.34 s |
| K | 9000 MHz | 40 MHz | 250 | 20 ms | 5.00 s |
| 24 priority | 250 MHz | 40 MHz | 7 | 50 ms | 0.35 s |
| 2.4 | 83.5 MHz | 40 MHz | 3 | 20 ms | 0.06 s |
| GNSS | 8 windows | 40 MHz | 8 | 100 ms | 0.80 s |
| Tuning/LO settle | 428 retunes | — | — | 5 ms | 2.14 s |
| Retry reserve | — | — | — | 20% | 2.31 s |
| **Total** | | | **428** | | **≈14.0 s** |

This is the budget for the USRP B210 with 40 MHz tiles. Actual values depend on the SDR, downconverter, USB/network, and achievable sample rates; they are measured in preflight and recorded in the attestation.

## 2.9 Noise budget, sensitivity, and dynamic range

### Cascaded NF (Friis)

```text
F_total = F1 + (F2 − 1)/G1 + (F3 − 1)/(G1G2) + ...
NF_dB = 10 log10(F_total)
```

Examples (design targets, not guarantees):

| Signal chain | F_total | NF |
|---|---:|---:|
| Ku: LNA 1.8 dB / 25 dB → BPF 1 dB → downconverter 5 dB / 20 dB → SDR 7 dB | 1.523 | 1.83 dB |
| K: LNA 2.0 dB / 20 dB → YIG 2 dB → downconverter 6 dB / 15 dB → SDR 7 dB | 1.640 | 2.15 dB |
| 2.4: LNA 1.2 dB / 20 dB → BPF 1 dB → SDR 7 dB | 1.371 | 1.37 dB |
| GNSS: active antenna 1.5 dB / 35 dB → splitter 3.5 dB → cable 1 dB → SDR 7 dB | 1.417 | 1.51 dB |

### Sensitivity

```text
P_min = −174 dBm/Hz + NF + 10 log10(B) + SNR_req
```

| Signal chain | B | NF | SNR_req | P_min |
|---|---:|---:|---:|---:|
| Ku/K | 40 MHz | 4 dB | 10 dB | −84.0 dBm |
| 2.4 | 40 MHz | 2.5 dB | 10 dB | −85.5 dBm |
| GNSS | 20 MHz | 2.5 dB | — | use C/N0, not SNR |

For GNSS: the noise in 20 MHz is ≈ `−174 + 2.5 + 73 = −98.5 dBm`; a −130 dBm signal gives a C/N0 of about 41.5 dB-Hz. That is why the GNSS detector works with C/N0, AGC, and the noise floor rather than with "SNR > 10 dB".

### Dynamic range

- 12-bit ADC: theoretical SNR ≈ 74 dB, SFDR depends on the SDR; the 8-bit HackRF is substantially worse.
- Verify `P1dB`, `IP3`, `SFDR`, and the maximum SDR input; use the step attenuator for strong signals.
- For GNSS, use SAW filters and protection against out-of-band cellular/Wi-Fi; otherwise the AGC/ADC are desensitized.
- For Ku/K, use the limiter and attenuator ahead of the LNA; otherwise a strong radar or interference burns out the input.

## 2.10 LO, phase, and time

| Parameter | Ku/K | GNSS |
|---|---|---|
| Reference | GPSDO/OCXO 10 MHz | GPSDO 10 MHz + PPS |
| Allan deviation | < 1e-10 @ 1 s | < 1e-11 @ 1 s |
| LO phase noise | < −90 dBc/Hz @ 10 kHz | not critical for C/N0, but important for the timestamp |
| LO retuning | < 5 ms | — |
| Timestamp | < 10 µs | < 1 µs, PPS |
| Without a reference | acceptable for jamming, but with degradation | GNSS P4 prohibited |

## 2.11 Preflight and `CoverageAttestation`

Checks at startup:

1. `open()` and `get_capabilities()`.
2. For each tile: `set_frequency`, `set_sample_rate`, `set_gain`, `set_bandwidth`.
3. **Read back** the actual values from the driver; a deviation > 1% is `FAILED`.
4. LO lock and frequency stability (if a sensor is available).
5. Capture 1 s of noise: DC offset, IQ imbalance, spurs, noise floor.
6. Compare NF/image rejection against the calibration; in the field, apply a tolerance.
7. Check the timestamp/PPS and monotonicity.
8. Check that there is no saturation/overflow.
9. Record the attestation with `calibration_hash` and `valid_until`.
10. Only `VERIFIED` tiles enter the `ScanPlan`.

**Prohibited:** treating `set_center_freq(12e9)` as proof of 12–18 GHz reception. The center frequency is a necessary but not sufficient condition. For Ku/K the LO/IF/image/NF checks are mandatory; for 2.4, verify that the SDR really covers 2.4 (the RTL-SDR does not); for GNSS, verify the band and the antenna.

## 2.12 Calibration

- **Laboratory:** generator + step attenuator + power meter + noise source + analyzer; for each tile — frequency response, gain, NF, image rejection, P1dB, LO leakage, phase noise.
- **Field:** noise baseline, LO lock, temperature, absence of saturation; active injection is not used in operation.
- **Interval:** every 6 months, after replacing a cable/antenna/LNA, after a temperature swing > 10 °C, after repair.
- **Format:** JSON with `calibration_id`, `band_id`, `tile_id`, `serial`, `measurements`, `uncertainty`, `hash`, `valid_until`.
- **Rule:** if the calibration is expired, the tile becomes `PARTIAL`; detector thresholds do not change, but confidence is reduced.

## 2.13 What must be measured on the bench

| Measurement | Instrument | Criterion |
|---|---|---|
| Frequency response per tile | generator + power meter | flatness < 3 dB |
| NF | noise source / Y-factor | within ±1 dB of the calculated value |
| Image rejection | generator at `f_IM` | Ku ≥ 40 dB; K ≥ 45 dB |
| LO phase noise | phase noise analyzer | < −90 dBc/Hz @ 10 kHz |
| LO switching | oscilloscope/logger | < 5 ms |
| P1dB / IP3 | two-tone test | no compression at the expected maximum + 10 dB |
| Saturation | strong out-of-band signal | no ADC overload |
| GNSS C/N0 | real sky + receiver | C/N0 within the expected range |
| Timestamp/PPS | oscilloscope | < 1 µs (GNSS), < 10 µs (Ku/K) |
| 2.4 isolation | nearby Wi-Fi | no false confirmations |

## 2.14 Risks

| Risk | Impact | Mitigation |
|---|---|---|
| K image rejection insufficient | false signals at the 18–20/25–27 edges | YIG tracking / switched BPF; tone test |
| LO phase noise / spurs | masking of weak signals | OCXO/GPSDO, shielding, filtering |
| GNSS antenna splitter / DC | signal loss, damage | bias tee, DC block, current check |
| GNSS receiver spoofed | false navigation data | RAWX, multi-constellation, independent reference |
| 2.4 overload | IMD and false detections | attenuator, BPF, gain-invariance check |
| RTL-SDR misconception | "2.4 GHz works" | explicit prohibition in the attestation |
| HackRF 8-bit | low DR | portable/narrowband mode only |
| Ku/K cables/connectors | loss, instability | phase-stable cables, torque, calibration |
