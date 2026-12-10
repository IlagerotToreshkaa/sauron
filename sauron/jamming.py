"""Детектор помех (РЭБ) — levels S1/S2/S3 (docs/01 §1.4, docs/03 §3.8).

S1 ELEVATED_POWER   — шумовая полка/мощность выше baseline.
S2 SPECTRAL_CHANGE  — отклонение спектра от опорного (если baseline задан).
S3 JAMMING_CONFIRMED— классифицированная помеха:
                       cw / narrowband / broadband / swept / pulsed.

Единицы: `noise_floor_dbfs_hz` — PSD на Гц; `noise_floor_dbfs` — интегральная
мощность полосы относительно full-scale. Пороги S1 и уровни severity используют
интегральную мощность (не пиковый бин), чтобы не завышать CW из-за processing gain.
"""

from __future__ import annotations

import numpy as np

from . import dsp
from .core import Claim, Evidence, JammerFinding

DEFAULTS = {
    "tone_min_db": 8.0,          # порог "пик над полкой" для CW/narrowband
    "tone_min_total_db": 8.0,    # мин. интегральная мощность над шумом (отсекает линии GNSS)
    "cw_max_bins": 12,           # макс. ширина (-3дБ) в бинах для CW
    "elevated_threshold_dbfs": -18.0,  # интегральный порог полки для S1 (калибруется)
    "elevated_min_db": 6.0,      # превышение baseline для S1
    "spectral_change_db": 3.0,   # порог отклонения от baseline для S2
    "pulse_thresh_db": 6.0,      # порог "вкл" над медианой огибающей
    "pulse_max_duty": 0.85,      # выше — не считаем импульсной
    "swept_min_span_frac": 0.15, # мин. размах качания (доля fs)
    "swept_min_r2": 0.90,        # мин. линейность траектории
    "nperseg": 4096,
}


class JammingDetector:
    def __init__(self, config: dict | None = None):
        self.cfg = {**DEFAULTS, **(config or {})}

    def detect(self, x: np.ndarray, fs: float,
               baseline_psd: np.ndarray | None = None,
               baseline_floor_dbfs: float | None = None) -> dict:
        x = np.asarray(x)
        nperseg = int(self.cfg["nperseg"])
        findings: list[JammerFinding] = []
        evidences: list[Evidence] = []
        metrics: dict = {}

        stats = dsp.iq_stats(x)
        metrics["stats"] = stats

        freqs, psd = dsp.welch_psd(x, fs, nperseg=nperseg)
        psd_db = dsp.db(psd)
        nf = dsp.noise_floor(psd)                 # Вт/Гц
        nf_dbfs_hz = 10 * np.log10(nf)
        nf_dbfs = 10 * np.log10(nf * fs)          # интегральная мощность полосы
        metrics["noise_floor_dbfs_hz"] = round(nf_dbfs_hz, 3)
        metrics["noise_floor_dbfs"] = round(nf_dbfs, 3)
        bin_hz = fs / nperseg

        # --- S1: повышенная мощность / широкополосная забивка -----------------
        elev_ref = baseline_floor_dbfs
        if elev_ref is None and baseline_psd is not None:
            elev_ref = 10 * np.log10(dsp.noise_floor(baseline_psd) * fs)
        elevated = False
        if elev_ref is not None:
            elevation_db = nf_dbfs - elev_ref
            metrics["elevation_db"] = round(elevation_db, 3)
            if elevation_db >= self.cfg["elevated_min_db"]:
                elevated = True
                metrics["elevated_ref"] = "baseline"
        else:
            metrics["elevation_db"] = None
            if nf_dbfs >= self.cfg["elevated_threshold_dbfs"]:
                elevated = True
                metrics["elevated_ref"] = "absolute_threshold"
        if elevated:
            evidences.append(Evidence(
                claim=Claim.ELEVATED_POWER.value, band="gnss", confidence=0.7,
                details={"noise_floor_dbfs": round(nf_dbfs, 2),
                         "elevation_db": metrics.get("elevation_db")},
            ))

        # --- S2: спектральное изменение относительно baseline -----------------
        if baseline_psd is not None:
            a, b = psd_db, dsp.db(baseline_psd)
            n = min(len(a), len(b))
            a_c = a[len(a) // 2 - n // 2: len(a) // 2 - n // 2 + n]
            b_c = b[len(b) // 2 - n // 2: len(b) // 2 - n // 2 + n]
            dev = float(np.mean(np.abs(a_c - b_c)))
            metrics["spectral_deviation_db"] = round(dev, 3)
            if dev >= self.cfg["spectral_change_db"]:
                evidences.append(Evidence(
                    claim=Claim.SPECTRAL_CHANGE.value, band="gnss", confidence=0.6,
                    details={"deviation_db": round(dev, 2)},
                ))
        else:
            metrics["spectral_deviation_db"] = None

        # --- S3: качающаяся помеха (первой, чтобы подавить ложные narrowband) --
        swept = self._detect_swept(x, fs, metrics)

        # --- S3: тональные и узкополосные помехи ------------------------------
        tone_findings = self._detect_tones(psd_db, freqs, nf_dbfs_hz, bin_hz, nf_dbfs)
        if swept is not None:
            lo = swept.freq_hz - swept.bandwidth_hz / 2
            hi = swept.freq_hz + swept.bandwidth_hz / 2
            tone_findings = [f for f in tone_findings
                             if not (f.freq_hz is not None and lo <= f.freq_hz <= hi)]
        findings.extend(tone_findings)
        if swept is not None:
            findings.append(swept)

        # --- S3: импульсная помеха --------------------------------------------
        pulsed = self._detect_pulsed(x, fs, metrics)
        if pulsed is not None:
            findings.append(pulsed)

        # --- S3: широкополосная забивка (elevation + плоский спектр) ----------
        if elevated:
            flat = self._flatness(psd_db)
            metrics["spectral_flatness_db"] = round(flat, 3)
            if flat < 3.0:
                above = metrics.get("elevation_db")
                if above is None:
                    above = nf_dbfs - self.cfg["elevated_threshold_dbfs"]
                findings.append(JammerFinding(
                    type="broadband",
                    details={"flatness_db": round(flat, 2),
                             "floor_dbfs": round(nf_dbfs, 2),
                             "above_threshold_db": round(float(above), 2)},
                ))

        # каждое подтверждённое finding -> evidence S3
        for f in findings:
            evidences.append(Evidence(
                claim=Claim.JAMMING_CONFIRMED.value, band="gnss", confidence=0.85,
                details=f.to_dict(),
            ))

        return {"findings": findings, "metrics": metrics, "evidences": evidences,
                "freqs": freqs, "psd_db": psd_db}

    # ------------------------------------------------------------------ utils
    def _detect_tones(self, psd_db, freqs, nf_dbfs_hz, bin_hz, nf_dbfs):
        """Детекция CW/узкополосных по непрерывным участкам спектра над порогом."""
        out: list[JammerFinding] = []
        above = psd_db > (nf_dbfs_hz + self.cfg["tone_min_db"])
        idx = np.where(above)[0]
        if len(idx) == 0:
            return out
        splits = np.where(np.diff(idx) > 1)[0]
        for reg in np.split(idx, splits + 1):
            if len(reg) == 0:
                continue
            p = int(reg[np.argmax(psd_db[reg])])
            peak_db = float(psd_db[p])
            level_db = peak_db - nf_dbfs_hz
            total = float(np.sum(10 ** (psd_db[reg] / 10.0)) * bin_hz)
            level_total_db = round(10 * np.log10(total) - nf_dbfs, 2)
            if level_total_db < self.cfg["tone_min_total_db"]:
                continue  # подшумовая линия (напр., гребёнка кода GNSS) — не помеха
            nbins = int(len(reg))
            bw = nbins * bin_hz
            jtype = "cw" if nbins <= self.cfg["cw_max_bins"] else "narrowband"
            out.append(JammerFinding(
                type=jtype,
                freq_hz=float(freqs[p]),
                level_db=round(level_db, 2),
                level_total_db=level_total_db,
                bandwidth_hz=round(bw, 2),
                details={"peak_bins": nbins},
            ))
        return out

    @staticmethod
    def _flatness(psd_db):
        nf = np.percentile(psd_db, 10.0)
        mask = psd_db <= nf + 3.0
        if np.sum(mask) < 10:
            return float(np.std(psd_db))
        return float(np.std(psd_db[mask]))

    def _detect_swept(self, x, fs, metrics):
        t, f, S = dsp.spectrogram(x, fs, nperseg=2048, overlap=0.5)
        if S.shape[1] < 4:
            return None
        Sdb = dsp.db(S)
        floor = float(np.percentile(Sdb, 10.0))
        active = []
        for j in range(S.shape[1]):
            col = Sdb[:, j]
            imax = int(np.argmax(col))
            if col[imax] > floor + self.cfg["tone_min_db"]:
                active.append((t[j], f[imax], col[imax]))
        if len(active) < 4:
            return None
        ta = np.array([a[0] for a in active])
        fa = np.array([a[1] for a in active])
        if np.std(ta) < 1e-12:
            return None
        a, b = np.polyfit(ta, fa, 1)
        fpred = a * ta + b
        ss_res = float(np.sum((fa - fpred) ** 2))
        ss_tot = float(np.sum((fa - np.mean(fa)) ** 2))
        r2 = 1 - ss_res / ss_tot if ss_tot > 0 else 0.0
        span = float(np.max(fa) - np.min(fa))
        metrics["swept_span_hz"] = round(span, 2)
        metrics["swept_r2"] = round(r2, 3)
        if r2 >= self.cfg["swept_min_r2"] and span >= self.cfg["swept_min_span_frac"] * fs:
            return JammerFinding(
                type="swept",
                freq_hz=float(np.mean(fa)),
                bandwidth_hz=round(span, 2),
                details={"sweep_rate_hz_s": round(float(a), 2), "r2": round(r2, 3)},
            )
        return None

    def _detect_pulsed(self, x, fs, metrics):
        win = max(64, int(fs * 1e-3))  # окно ~1 мс
        p = dsp.short_time_power(x, win)
        if len(p) < 8:
            return None
        p_db = dsp.db(p)
        thr = float(np.median(p_db)) + self.cfg["pulse_thresh_db"]
        on = p_db > thr
        duty = float(np.mean(on))
        metrics["pulse_duty"] = round(duty, 3)
        if duty >= self.cfg["pulse_max_duty"] or duty == 0.0:
            return None
        edges = np.where(np.diff(on.astype(int)) == 1)[0]
        if len(edges) < 2:
            return None
        periods = np.diff(edges) * (win / fs)
        period = float(np.median(periods))
        reg = float(np.std(periods) / max(np.mean(periods), 1e-9))
        metrics["pulse_period_s"] = round(period, 4)
        metrics["pulse_regularity"] = round(reg, 3)
        if reg < 0.4:
            return JammerFinding(
                type="pulsed",
                details={"period_s": round(period, 4),
                         "duty": round(duty, 3),
                         "regularity": round(reg, 3)},
            )
        return None
