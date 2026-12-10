"""DSP-ядро (docs/01 §1.4 шаги 6–7; ADR-007: NumPy, без SciPy).

Реализовано на чистом NumPy: Welch PSD, CFAR-порог, спектрограмма (STFT),
поиск пиков с prominence, статистики IQ и признаки для детекторов.
"""

from __future__ import annotations

import numpy as np


def _window(name: str, n: int) -> np.ndarray:
    if n <= 1:
        return np.ones(1)
    i = np.arange(n)
    if name == "hann":
        return 0.5 - 0.5 * np.cos(2 * np.pi * i / (n - 1))
    if name == "blackman_harris":
        a0, a1, a2, a3 = 0.35875, 0.48829, 0.14128, 0.01168
        return (a0 - a1 * np.cos(2 * np.pi * i / (n - 1))
                + a2 * np.cos(4 * np.pi * i / (n - 1))
                - a3 * np.cos(6 * np.pi * i / (n - 1)))
    return np.ones(n)  # rectangular


def welch_psd(x: np.ndarray, fs: float, nperseg: int = 4096,
               overlap: float = 0.5, window: str = "hann") -> tuple[np.ndarray, np.ndarray]:
    """Оценка PSD методом Уэлча. Возвращает (freqs_centered, psd_linear_W_per_Hz)."""
    x = np.asarray(x)
    n = len(x)
    if nperseg > n:
        nperseg = max(64, 1 << int(np.log2(n)))
    nperseg = int(nperseg)
    step = max(1, int(nperseg * (1 - overlap)))
    w = _window(window, nperseg)
    norm = float(np.sum(w * w))
    nseg = 0
    psd = np.zeros(nperseg, dtype=np.float64)
    pos = 0
    while pos + nperseg <= n:
        seg = x[pos:pos + nperseg]
        if np.iscomplexobj(x):
            seg = seg.astype(np.complex128)
        else:
            seg = seg.astype(np.float64)
        psd += np.abs(np.fft.fft(seg * w)) ** 2
        nseg += 1
        pos += step
    if nseg == 0:
        nseg = 1
        seg = np.zeros(nperseg, dtype=np.complex128 if np.iscomplexobj(x) else np.float64)
        seg[:n] = x
        psd += np.abs(np.fft.fft(seg * w)) ** 2
    psd /= (nseg * norm)
    psd /= fs  # -> Вт/Гц (для комплексного сигнала двусторонняя)
    freqs = np.fft.fftshift(np.fft.fftfreq(nperseg, 1.0 / fs))
    psd = np.fft.fftshift(psd)
    return freqs, psd


def cfar_threshold(psd: np.ndarray, pfa: float = 1e-3, guard: int = 8, train: int = 32) -> np.ndarray:
    """Одномерный CA-CFAR порог поверх PSD (для детекции спектральных пиков).

    Возвращает массив порогов той же длины. Для шума с экспоненциальным
    распределением магнитуды^2 порог = mean_train * alpha, где
    alpha = N_train * (pfa^(-1/N_train) - 1).
    """
    n = len(psd)
    train = max(1, int(train))
    guard = max(0, int(guard))
    half = train // 2
    alpha = train * (pfa ** (-1.0 / train) - 1.0)
    thr = np.zeros(n, dtype=np.float64)
    for i in range(n):
        lo = max(0, i - half - guard)
        hi = min(n, i + half + guard + 1)
        # исключаем guard-зону вокруг i
        idx = list(range(lo, max(lo, i - guard))) + list(range(min(hi, i + guard + 1), hi))
        if idx:
            mean = np.mean(psd[idx])
        else:
            mean = np.mean(psd)
        thr[i] = mean * alpha
    return thr


def spectrogram(x: np.ndarray, fs: float, nperseg: int = 1024,
                overlap: float = 0.5, window: str = "hann") -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """STFT-спектрограмма. Возвращает (times, freqs_centered, S_linear)."""
    x = np.asarray(x)
    nperseg = int(nperseg)
    step = max(1, int(nperseg * (1 - overlap)))
    w = _window(window, nperseg)
    cols = []
    pos = 0
    n = len(x)
    while pos + nperseg <= n:
        seg = x[pos:pos + nperseg]
        seg = seg.astype(np.complex128) if np.iscomplexobj(x) else seg.astype(np.float64)
        cols.append(np.fft.fftshift(np.fft.fft(seg * w)))
        pos += step
    S = np.abs(np.array(cols)).T ** 2 if cols else np.zeros((nperseg, 0))
    freqs = np.fft.fftshift(np.fft.fftfreq(nperseg, 1.0 / fs))
    times = (np.arange(S.shape[1]) * step) / fs
    return times, freqs, S


def find_peaks(y: np.ndarray, height: float | None = None, distance: int = 1,
               prominence: float = 0.0) -> np.ndarray:
    """Поиск локальных максимумов (аналог scipy.signal.find_peaks, без SciPy)."""
    y = np.asarray(y, dtype=np.float64)
    n = len(y)
    if n < 3:
        return np.array([], dtype=np.int64)
    idx = np.where((y[1:-1] >= y[:-2]) & (y[1:-1] >= y[2:]) & (y[1:-1] > y[0]) & (y[1:-1] > y[-1]))[0] + 1
    # убрать плато: оставить середину равных участков
    if height is not None:
        idx = idx[y[idx] >= height]
    if len(idx) > 1 and distance > 1:
        order = np.argsort(-y[idx])
        keep = np.ones(len(idx), dtype=bool)
        for i in order:
            if not keep[i]:
                continue
            d = np.abs(idx - idx[i])
            keep[(d > 0) & (d < distance)] = False
        idx = np.sort(idx[keep])
    if prominence > 0 and len(idx):
        idx = idx[_prominence(y, idx) >= prominence]
    return idx


def _prominence(y: np.ndarray, peaks: np.ndarray) -> np.ndarray:
    """Упрощённая prominence: высота над большим из двух минимумов до ближайшего более высокого пика."""
    prom = np.zeros(len(peaks))
    for k, p in enumerate(peaks):
        h = y[p]
        # влево
        left_min = h
        i = p - 1
        while i >= 0:
            if y[i] < left_min:
                left_min = y[i]
            if y[i] > h:
                break
            i -= 1
        # вправо
        right_min = h
        j = p + 1
        while j < len(y):
            if y[j] < right_min:
                right_min = y[j]
            if y[j] > h:
                break
            j += 1
        prom[k] = h - max(left_min, right_min)
    return prom


def noise_floor(psd: np.ndarray) -> float:
    """Робастная оценка шумовой полки = 10-й процентиль PSD.

    Процентиль устойчив к частично-полосным сигналам (CW/swept/narrowband),
    в отличие от медианы, которую широкополосный сигнал задирает.
    """
    return float(np.percentile(psd, 10.0))


def iq_stats(x: np.ndarray) -> dict:
    """Статистики IQ: смещение, дисбаланс, crest factor, PAPR, эксцесс."""
    x = np.asarray(x)
    n = len(x)
    re = x.real if np.iscomplexobj(x) else x
    im = x.imag if np.iscomplexobj(x) else np.zeros_like(re)
    power = np.abs(x) ** 2
    total_power = float(np.mean(power)) if n else 0.0
    rms = float(np.sqrt(total_power))
    peak = float(np.max(np.abs(x))) if n else 0.0

    def _kurt(v):
        v = v - np.mean(v)
        m2 = float(np.mean(v ** 2))
        m4 = float(np.mean(v ** 4))
        return (m4 / (m2 * m2) - 3.0) if m2 > 0 else 0.0

    var_i = float(np.var(re)) if n else 0.0
    var_q = float(np.var(im)) if n else 0.0
    return {
        "n_samples": int(n),
        "mean_i": float(np.mean(re)) if n else 0.0,
        "mean_q": float(np.mean(im)) if n else 0.0,
        "dc_offset": float(np.abs(np.mean(x))) if n else 0.0,
        "var_i": var_i,
        "var_q": var_q,
        "total_power": total_power,
        "rms": rms,
        "peak": peak,
        "crest_factor": (peak / rms) if rms > 0 else 0.0,
        "papr_db": (10 * np.log10(peak ** 2 / total_power)) if total_power > 0 else 0.0,
        "iq_power_imbalance_db": (10 * np.log10(var_i / var_q)) if var_q > 0 else 0.0,
        "kurtosis_i": _kurt(re),
        "kurtosis_q": _kurt(im),
    }


def short_time_power(x: np.ndarray, win: int) -> np.ndarray:
    """Мощность по неперекрывающимся окнам (для детекции импульсной помехи)."""
    x = np.asarray(x)
    win = max(1, int(win))
    n = len(x) // win
    if n == 0:
        return np.array([float(np.mean(np.abs(x) ** 2))])
    xf = x[:n * win].reshape(n, win)
    return np.mean(np.abs(xf) ** 2, axis=1)


def db(x: np.ndarray, floor: float = 1e-30) -> np.ndarray:
    return 10 * np.log10(np.asarray(x) + floor)


def to_db(x: np.ndarray, ref: float | None = None, floor: float = 1e-30) -> np.ndarray:
    """dB. Если ref задан — относительный уровень, иначе абсолютный по мощности."""
    v = 10 * np.log10(np.asarray(x) + floor)
    if ref is not None:
        v = v - 10 * np.log10(ref + floor)
    return v
