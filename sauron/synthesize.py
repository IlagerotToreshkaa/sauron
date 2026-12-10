"""Симулятор синтетических IQ-сценариев с ground truth (Simulation Mode).

Каждый сценарий возвращает (samples, meta) и метаданные ground truth, которые
используются самопроверкой (analyzer.py --self-test). Отсчёты — комплексные
float64, шумовой полки ~ -31 dBFS при fs=5 МГц.
"""

from __future__ import annotations

import json

import numpy as np

from . import gnss

DEFAULT_FS = 5.0e6
NOISE_SIGMA = 0.02          # -> Pn = 2*sigma^2 = 8e-4 (~ -31 dBFS)
GNSS_IF = 0.0               # GPS размещается на нулевой ПЧ (комплексная baseband)

SCENARIOS = [
    "clean", "cw", "narrowband", "broadband", "swept", "pulsed",
    "gps_authentic", "gps_spoof", "gps_jammed",
]


def _noise(n: int, rng) -> np.ndarray:
    return (rng.standard_normal(n) + 1j * rng.standard_normal(n)) * NOISE_SIGMA


def _add_tone(x, t, freq, amp):
    return x + amp * np.exp(1j * 2 * np.pi * freq * t)


def _add_gps(x, t, fs, prns, dopplers, cn0_db, code_phases, rng):
    """Добавляет GPS L1 C/A-сигналы нескольких PRN. cn0_db задаёт C/N0 каждого."""
    chip_rate = gnss.CHIP_RATE
    nav_bit_ms = 20.0
    for prn, fd, cn0, phase_chips in zip(prns, dopplers, cn0_db, code_phases):
        code = gnss.generate_ca_code(prn)
        cn0_lin = 10 ** (cn0 / 10.0)
        pn = 2 * NOISE_SIGMA ** 2
        a = np.sqrt(cn0_lin * pn / fs)  # сигнал ниже шума
        # строим полный код на fs с нужным сдвигом фазы
        code_fs = gnss.upsample_code(code, fs)
        shift = int(round(phase_chips / chip_rate * fs)) % len(code_fs)
        code_fs = np.roll(code_fs, -shift)
        n = len(t)
        reps = int(np.ceil(n / len(code_fs)))
        code_rep = np.tile(code_fs, reps)[:n]
        # навигационные данные (случайные ±1 каждые 20 мс)
        n_bits = int(np.ceil(n / (nav_bit_ms * 1e-3 * fs)))
        bits = rng.integers(0, 2, n_bits) * 2 - 1
        bit_fs = np.repeat(bits, int(round(nav_bit_ms * 1e-3 * fs)))
        bit_fs = np.tile(bit_fs, 2)[:n]
        carrier = np.exp(1j * (2 * np.pi * (GNSS_IF + fd) * t + rng.uniform(0, 2 * np.pi)))
        x = x + a * code_rep * bit_fs * carrier
    return x


def synthesize(scenario: str, fs: float = DEFAULT_FS, duration: float = 0.2,
               seed: int = 0) -> tuple[np.ndarray, dict]:
    """Генерирует сценарий. Возвращает (samples, meta)."""
    if scenario not in SCENARIOS:
        raise ValueError(f"Неизвестный сценарий '{scenario}'. Доступны: {SCENARIOS}")
    rng = np.random.default_rng(seed)
    n = int(fs * duration)
    t = np.arange(n) / fs
    x = _noise(n, rng)
    gt = {"scenario": scenario, "threats": []}
    meta = {
        "sample_rate_hz": fs, "center_freq_hz": 1575.42e6, "gnss_if_hz": GNSS_IF,
        "duration_s": duration, "seed": seed, "ground_truth": gt,
    }

    if scenario == "clean":
        pass

    elif scenario == "cw":
        x = _add_tone(x, t, 0.3 * fs, 0.08)
        gt["threats"] = ["cw"]

    elif scenario == "narrowband":
        # полосовой шум 30 кГц вокруг 0.3*fs (одна полоса)
        bw = 30e3
        f0 = 0.3 * fs
        X = np.fft.fft(rng.standard_normal(n) + 1j * rng.standard_normal(n))
        f = np.fft.fftfreq(n, 1 / fs)
        mask = np.abs(f - f0) <= bw / 2
        X[~mask] = 0
        j = np.fft.ifft(X)
        j = j / (np.sqrt(np.mean(np.abs(j) ** 2)) + 1e-12) * 0.3
        x = x + j
        gt["threats"] = ["narrowband"]

    elif scenario == "broadband":
        # поднять полку шума на ~13 дБ (широкополосная забивка)
        extra = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) * 0.12
        x = x + extra
        gt["threats"] = ["broadband"]

    elif scenario == "swept":
        # линейный chirp от -0.4*fs до +0.4*fs
        f0, f1 = -0.4 * fs, 0.4 * fs
        inst = f0 + (f1 - f0) * t / t[-1]
        phase = 2 * np.pi * np.cumsum(inst) / fs
        x = x + 0.08 * np.exp(1j * phase)
        gt["threats"] = ["swept"]

    elif scenario == "pulsed":
        # периодические всплески широкополосного шума (период 20 мс, скважность 0.5)
        period = 20e-3
        duty = 0.5
        on = ((t % period) < duty * period).astype(float)
        burst = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) * 0.08 * on
        x = x + burst
        gt["threats"] = ["pulsed"]

    elif scenario == "gps_authentic":
        prns = [1, 2, 3, 4, 5, 6]
        dopplers = [-4000, -2000, -500, 1500, 2800, 4000]
        cn0 = [42, 41, 43, 40, 44, 42]
        phases = [0, 100, 200, 300, 400, 500]
        x = _add_gps(x, t, fs, prns, dopplers, cn0, phases, rng)
        gt["threats"] = ["gps_authentic"]

    elif scenario == "gps_spoof":
        # много PRN с одинаковым Доплером и избыточной мощностью -> спуфинг
        prns = [1, 2, 3, 4, 5, 6, 7, 8]
        dopplers = [1200] * len(prns)
        cn0 = [66] * len(prns)
        phases = [0, 50, 100, 150, 200, 250, 300, 350]
        x = _add_gps(x, t, fs, prns, dopplers, cn0, phases, rng)
        gt["threats"] = ["gps_spoof"]

    elif scenario == "gps_jammed":
        # аутентичный GPS + CW-помеха поверх
        prns = [1, 2, 3, 4, 5, 6]
        dopplers = [-4000, -2000, -500, 1500, 2800, 4000]
        cn0 = [42, 41, 43, 40, 44, 42]
        phases = [0, 100, 200, 300, 400, 500]
        x = _add_gps(x, t, fs, prns, dopplers, cn0, phases, rng)
        x = _add_tone(x, t, 0.1 * fs, 0.1)  # CW вне центра (не путать с DC-offset)
        gt["threats"] = ["gps_authentic", "cw"]

    return x, meta


def write_scenario(path: str, x: np.ndarray, meta: dict, dtype: str = "int16") -> str:
    """Пишет IQ (interleaved) + sidecar JSON с метаданными. Возвращает path JSON."""
    from . import iq_io
    import os
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    iq_io.save_iq(path, x, dtype=dtype)
    meta["dtype"] = dtype
    meta["n_samples"] = int(len(x))
    sidecar = path + ".json"
    with open(sidecar, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    return sidecar
