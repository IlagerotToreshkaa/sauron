"""GNSS-детектор: GPS L1 C/A аквизиция и признаки спуфинга (P1/P2/P3).

Реализовано:
  * генерация C/A-кода (Gold-код) PRN 1..32 (с самопроверкой по первым 10 чипам);
  * FFT-аквизиция: совместный грубый поиск по Доплеру для всех PRN + уточнение
    только для перспективных PRN; оценка C/N0;
  * эвристики спуфинга: кластеризация Доплера (один передатчик), избыточная
    мощность, аномально много сильных PRN.

Ограничение (docs/01 §1.9): по одному IQ-файлу максимум P3 (SUSPECTED).
"""

from __future__ import annotations

import numpy as np

from .core import Claim, Evidence, GnssDetection

CHIP_RATE = 1.023e6
CODE_LEN = 1023
MS = 1e-3

# Фазовые селекторы G2 для PRN 1..32 (IS-GPS-200, Table 3-I).
C_A_PHASE = {
    1: (2, 6), 2: (3, 7), 3: (4, 8), 4: (5, 9), 5: (1, 9), 6: (2, 10),
    7: (1, 8), 8: (2, 9), 9: (3, 10), 10: (2, 3), 11: (3, 4), 12: (5, 6),
    13: (6, 7), 14: (7, 8), 15: (8, 9), 16: (9, 10), 17: (1, 4), 18: (2, 5),
    19: (3, 6), 20: (4, 7), 21: (5, 8), 22: (6, 9), 23: (1, 3), 24: (4, 6),
    25: (5, 7), 26: (6, 8), 27: (7, 9), 28: (8, 10), 29: (1, 6), 30: (2, 7),
    31: (3, 8), 32: (4, 9),
}

# Первые 10 чипов каждого PRN в восьмеричной записи (для самопроверки).
FIRST10_OCTAL = {
    1: 0o1440, 2: 0o1620, 3: 0o1710, 4: 0o1744, 5: 0o1133, 6: 0o1455,
    7: 0o1131, 8: 0o1454, 9: 0o1626, 10: 0o1504, 11: 0o1642, 12: 0o1750,
    13: 0o1764, 14: 0o1772, 15: 0o1775, 16: 0o1776, 17: 0o1156, 18: 0o1467,
    19: 0o1633, 20: 0o1715, 21: 0o1746, 22: 0o1763, 23: 0o1063, 24: 0o1706,
    25: 0o1743, 26: 0o1761, 27: 0o1770, 28: 0o1774, 29: 0o1127, 30: 0o1453,
    31: 0o1625, 32: 0o1712,
}


def generate_ca_code(prn: int, length: int = CODE_LEN) -> np.ndarray:
    """Возвращает C/A-код как массив ±1 (длина 1023)."""
    s1, s2 = C_A_PHASE[prn]
    g1 = [1] * 10
    g2 = [1] * 10
    out = np.empty(length, dtype=np.float64)
    for i in range(length):
        out[i] = g1[9] ^ g2[s1 - 1] ^ g2[s2 - 1]
        fb1 = g1[2] ^ g1[9]
        g1 = [fb1] + g1[:9]
        fb2 = g2[1] ^ g2[2] ^ g2[5] ^ g2[7] ^ g2[8] ^ g2[9]
        g2 = [fb2] + g2[:9]
    return out * 2.0 - 1.0


def selfcheck_codes() -> bool:
    """Проверяет генератор по первым 10 чипам и автокорреляционным свойствам."""
    ok = True
    for prn in range(1, 33):
        code = generate_ca_code(prn)
        bits = ((code[:10] + 1) / 2).astype(int)
        val = 0
        for b in bits:
            val = (val << 1) | int(b)
        if val != FIRST10_OCTAL[prn]:
            ok = False
        r = np.correlate(code, code, mode="full")
        if int(r[CODE_LEN - 1]) != CODE_LEN:
            ok = False
        if int(np.sum(code)) != 1:
            ok = False
    return ok


def upsample_code(code: np.ndarray, fs: float, chip_rate: float = CHIP_RATE) -> np.ndarray:
    """Достраивает код (±1) до частоты дискретизации fs (zero-order hold)."""
    nsamp = max(1, int(round(fs * CODE_LEN / chip_rate)))
    idx = np.floor(np.arange(nsamp) * CODE_LEN / nsamp).astype(int)
    return code[idx]


def _parabolic_interp(y: np.ndarray, idx: int) -> float:
    if idx <= 0 or idx >= len(y) - 1:
        return float(idx)
    y0, y1, y2 = y[idx - 1], y[idx], y[idx + 1]
    denom = y0 - 2 * y1 + y2
    if abs(denom) < 1e-12:
        return float(idx)
    delta = 0.5 * (y0 - y2) / denom
    return float(idx + max(-0.5, min(0.5, delta)))


def _cn0_from_accum(accum: np.ndarray, pk: int, fs: float) -> float:
    """Оценка C/N0 (дБ-Гц) по накопленной корреляции.

    Шум оценивается по 10-му процентилю вне пика — это устойчиво к боковым
    лепесткам автокорреляции кода, которые задирают среднее у сильных сигналов.
    """
    n = len(accum)
    guard = max(8, n // 64)
    mask = np.ones(n, dtype=bool)
    mask[max(0, pk - guard):min(n, pk + guard + 1)] = False
    off = accum[mask]
    noise = float(np.percentile(off, 10.0)) if off.size else 1e-30
    r = float(accum[pk]) / max(noise, 1e-30)
    cn0_lin = max(0.0, (r - 1.0) / MS)
    return float(10 * np.log10(cn0_lin + 1e-30))


class GnssDetector:
    def __init__(self, config: dict | None = None):
        self.cfg = {
            "prns": list(range(1, 33)),
            "doppler_range": 5000.0,
            "doppler_step": 500.0,
            "fine_step": 50.0,
            "ms": 20,
            "cn0_min_detect": 35.0,   # ниже — не считаем сигналом (отсечка ложных пиков)
            "cn0_high_db": 60.0,      # выше — избыточная мощность (подозрение)
            "cluster_hz": 50.0,       # окно "одинакового" Доплера
            "min_cluster_prns": 3,    # сколько PRN с близким Доплером -> спуфинг
            "many_strong": 4,         # сколько сильных PRN одновременно
            "strong_cn0_db": 55.0,    # порог "сильного" PRN для many_strong
            "cross_corr_guard_db": 10.0,  # ниже max на N дБ -> кросс-корреляция, не сигнал
        }
        self.cfg.update(config or {})
        self._codes = {p: generate_ca_code(p) for p in self.cfg["prns"]}

    # ------------------------------------------------------------- acquisition
    def _coarse(self, x, fs, f_if):
        n_ms = int(round(fs * MS))
        t = np.arange(n_ms) / fs
        step = self.cfg["doppler_step"]
        fds = np.arange(-self.cfg["doppler_range"],
                        self.cfg["doppler_range"] + step * 0.5, step)
        code_ffts = {p: np.conj(np.fft.fft(upsample_code(c, fs)[:n_ms]))
                     for p, c in self._codes.items()}
        best = {p: [-np.inf, 0.0, 0, None] for p in self._codes}
        for fd in fds:
            accums = {p: np.zeros(n_ms) for p in self._codes}
            for m in range(self.cfg["ms"]):
                seg = x[m * n_ms:(m + 1) * n_ms]
                if len(seg) < n_ms:
                    break
                mix = seg * np.exp(-1j * 2 * np.pi * (f_if + fd) * t)
                F = np.fft.fft(mix)
                for p in self._codes:
                    accums[p] += np.abs(np.fft.ifft(F * code_ffts[p])) ** 2
            for p in self._codes:
                pk = int(np.argmax(accums[p]))
                v = float(accums[p][pk])
                if v > best[p][0]:
                    best[p] = [v, float(fd), pk, accums[p]]
        return best

    def _fine(self, x, fs, f_if, code, fd_coarse):
        n_ms = int(round(fs * MS))
        t = np.arange(n_ms) / fs
        code_fft = np.conj(np.fft.fft(upsample_code(code, fs)[:n_ms]))
        fstep = self.cfg["fine_step"]
        cstep = self.cfg["doppler_step"]
        fds = np.arange(fd_coarse - cstep, fd_coarse + cstep + fstep * 0.5, fstep)
        best_v, best_fd, best_pk, best_accum = -1.0, fd_coarse, 0, None
        for fd in fds:
            accum = np.zeros(n_ms)
            for m in range(self.cfg["ms"]):
                seg = x[m * n_ms:(m + 1) * n_ms]
                if len(seg) < n_ms:
                    break
                mix = seg * np.exp(-1j * 2 * np.pi * (f_if + fd) * t)
                accum += np.abs(np.fft.ifft(np.fft.fft(mix) * code_fft)) ** 2
            pk = int(np.argmax(accum))
            v = float(accum[pk])
            if v > best_v:
                best_v, best_fd, best_pk, best_accum = v, float(fd), pk, accum
        return best_fd, best_pk, best_accum

    # ------------------------------------------------------------------ detect
    def detect(self, x: np.ndarray, fs: float, f_if: float) -> dict:
        x = np.asarray(x)
        coarse = self._coarse(x, fs, f_if)
        detections: list[GnssDetection] = []
        metrics = {"acquisition": []}
        n_ms = int(round(fs * MS))
        min_det = self.cfg["cn0_min_detect"]

        for prn in self.cfg["prns"]:
            v, fd_c, pk_c, accum_c = coarse[prn]
            cn0_c = _cn0_from_accum(accum_c, pk_c, fs) if accum_c is not None else -999.0
            refined = False
            if cn0_c >= min_det - 6.0:  # перспективный — уточняем
                fd, pk, accum = self._fine(x, fs, f_if, self._codes[prn], fd_c)
                refined = True
            else:
                fd, pk, accum = fd_c, pk_c, accum_c
            peak = float(accum[pk])
            cn0 = _cn0_from_accum(accum, pk, fs)
            code_phase = _parabolic_interp(accum, pk)
            code_phase_chips = code_phase / (n_ms / CODE_LEN)
            metrics["acquisition"].append({
                "prn": prn, "doppler_hz": round(fd, 2), "cn0_db": round(cn0, 2),
                "code_phase_chips": round(code_phase_chips, 2), "peak": round(peak, 2),
                "refined": refined,
            })
            if cn0 >= min_det:
                detections.append(GnssDetection(
                    prn=prn, doppler_hz=fd, cn0_db=cn0,
                    code_phase_chips=code_phase_chips, correlation_peak=peak))

        # подавление кросс-корреляции: слабые пики на фоне сильного сигнала
        if detections:
            max_cn0 = max(d.cn0_db for d in detections)
            primary = [d for d in detections
                       if d.cn0_db >= max_cn0 - self.cfg["cross_corr_guard_db"]]
            metrics["n_crosscorr_suspect"] = len(detections) - len(primary)
            detections = primary

        spoof = self._spoofing_analysis(detections, metrics)
        return {"detections": detections, "metrics": metrics, **spoof}

    def _spoofing_analysis(self, dets: list[GnssDetection], metrics: dict) -> dict:
        indicators = []
        evidences: list[Evidence] = []
        n = len(dets)
        score = 0.0
        metrics["n_detected"] = n
        dopplers = np.array([d.doppler_hz for d in dets]) if dets else np.array([])
        cn0s = np.array([d.cn0_db for d in dets]) if dets else np.array([])

        spread = float(np.max(dopplers) - np.min(dopplers)) if n else 0.0
        metrics["doppler_spread_hz"] = round(spread, 2)
        metrics["cn0_max_db"] = round(float(np.max(cn0s)), 2) if n else None
        metrics["cn0_mean_db"] = round(float(np.mean(cn0s)), 2) if n else None

        # 1) кластер Доплера: >= N PRN с почти одинаковым Доплером -> один передатчик
        cluster = 0
        if n >= self.cfg["min_cluster_prns"]:
            dd = np.abs(dopplers[:, None] - dopplers[None, :])
            close = (dd <= self.cfg["cluster_hz"]).sum(axis=1)
            cluster = int(np.max(close)) if n else 0
        if cluster >= self.cfg["min_cluster_prns"]:
            indicators.append({
                "name": "doppler_cluster",
                "detail": f"{cluster} PRN с близким Доплером (≤ {self.cfg['cluster_hz']} Гц)",
                "weight": 50,
            })
            score += 50

        # 2) избыточная мощность
        if n and np.max(cn0s) >= self.cfg["cn0_high_db"]:
            indicators.append({
                "name": "high_cn0",
                "detail": f"C/N0 = {np.max(cn0s):.1f} дБ-Гц (выше {self.cfg['cn0_high_db']})",
                "weight": 20,
            })
            score += 20

        # 3) аномально много сильных PRN
        strong = int(np.sum(cn0s >= self.cfg["strong_cn0_db"])) if n else 0
        metrics["n_strong_prns"] = strong
        if strong >= self.cfg["many_strong"]:
            indicators.append({
                "name": "many_strong",
                "detail": f"{strong} PRN с C/N0 ≥ {self.cfg['strong_cn0_db']:.0f} дБ-Гц одновременно",
                "weight": 20,
            })
            score += 20

        # 4) аутентичный признак — широкий разброс Доплера
        metrics["authentic_like"] = bool(n >= 3 and spread > 300.0)

        score = min(100.0, score)
        metrics["spoof_score"] = round(score, 1)
        metrics["indicators"] = indicators

        if len(indicators) >= 1:
            tier = "P2" if (len(indicators) >= 2 or score >= 50) else "P1"
            evidences.append(Evidence(
                claim=Claim.SPOOFING_INDICATORS.value, band="gnss",
                confidence=min(0.9, 0.3 + 0.2 * len(indicators)),
                details={"tier": tier, "indicators": [i["name"] for i in indicators]},
            ))
        if score >= 60:
            evidences.append(Evidence(
                claim=Claim.GNSS_SPOOFING_SUSPECTED.value, band="gnss",
                confidence=min(0.85, score / 120.0),
                details={"score": round(score, 1), "note":
                         "P4 (CONFIRMED) требует нав. измерений и независимой опоры"},
            ))
        return {"indicators": indicators, "evidences": evidences, "spoof_score": score}
