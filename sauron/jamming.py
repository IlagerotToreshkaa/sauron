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
    # свип шире полосы записи (виден как периодические вспышки, docs/04 §4.2):
    "burst_win_us": 1.0,         # окно огибающей мощности, мкс
    "burst_thresh_db": 10.0,     # "вспышка": мощность окна выше тихой полки на N дБ
    "chirp_min_coherence": 0.5,  # когерентность оценки скорости ЛЧМ (0..1)
    "chirp_min_rate_hz_s": 1e9,  # мин. |скорость| свипа (1 кГц/мкс); медленнее — старый путь
    "env_min_line_db": 20.0,     # линия периодичности огибающей над медианой спектра
    "env_max_s": 0.5,            # сколько секунд записи брать для огибающей/ЛЧМ
    "nperseg": 4096,
    # zero-IF приёмники (HackRF, RTL-SDR, ...) дают на 0 Гц DC offset и утечку
    # гетеродина (LO leakage) — это артефакт приёмника, не помеха (docs/04 §4.3):
    "dc_remove": True,           # вычитать среднее перед спектральным анализом
    "dc_exclude_hz": 15e3,       # тоны/узкополосные с пиком в |f| < N Гц не считаем
                                 # помехой (0 / null — выключить, напр. для low-IF)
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

        stats = dsp.iq_stats(x)            # по сырым отсчётам (dc_offset виден)
        metrics["stats"] = stats
        dc_power = 0.0
        if self.cfg.get("dc_remove") and len(x):
            mu = np.mean(x)
            dc_power = float(np.abs(mu) ** 2)
            x = x - mu

        freqs, psd = dsp.welch_psd(x, fs, nperseg=nperseg)
        psd_db = dsp.db(psd)
        nf = dsp.noise_floor(psd)                 # Вт/Гц
        nf_dbfs_hz = 10 * np.log10(nf)
        nf_dbfs = 10 * np.log10(nf * fs)          # интегральная мощность полосы
        metrics["noise_floor_dbfs_hz"] = round(nf_dbfs_hz, 3)
        metrics["noise_floor_dbfs"] = round(nf_dbfs, 3)
        if dc_power > 0:
            # мощность вычтенного DC относительно интегральной мощности шума полосы
            metrics["dc_removed_db"] = round(10 * np.log10(dc_power) - nf_dbfs, 2)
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

        # --- признаки огибающей: тихая полка, импульсность, периодичность -----
        env = self._envelope_features(x, fs, metrics)

        # --- S3: качающаяся помеха (первой, чтобы подавить ложные narrowband) --
        swept = self._detect_swept_wideband(x, fs, env, metrics)
        if swept is None:
            swept = self._detect_swept(x, fs, metrics)

        # --- S3: тональные и узкополосные помехи ------------------------------
        tone_findings = self._detect_tones(psd_db, freqs, nf_dbfs_hz, bin_hz, nf_dbfs,
                                           metrics)
        full_band = swept is not None and swept.freq_hz is None  # быстрый свип по всей полосе
        if full_band:
            tone_findings = []  # свип покрывает всю полосу записи
        elif swept is not None:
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
        # (не дублируем: свип шире полосы тоже даёт плоский спектр Уэлча)
        if elevated and not full_band:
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
    def _detect_tones(self, psd_db, freqs, nf_dbfs_hz, bin_hz, nf_dbfs, metrics=None):
        """Детекция CW/узкополосных по непрерывным участкам спектра над порогом.

        Зона |f| < dc_exclude_hz вокруг 0 Гц исключается: там DC offset и утечка
        гетеродина zero-IF приёмника. Помеха шире этой зоны всё равно видна по
        бинам за её пределами.
        """
        out: list[JammerFinding] = []
        above = psd_db > (nf_dbfs_hz + self.cfg["tone_min_db"])
        dc_hz = float(self.cfg.get("dc_exclude_hz") or 0.0)
        if dc_hz > 0:
            dc_zone = np.abs(freqs) < max(dc_hz, bin_hz)
            if metrics is not None:
                metrics["dc_exclude_hz"] = dc_hz
                metrics["dc_spike_db"] = round(float(np.max(psd_db[dc_zone]) - nf_dbfs_hz), 2)
            above &= ~dc_zone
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

    def _envelope_features(self, x, fs, metrics):
        """Огибающая мощности в окнах ~1 мкс и её статистики.

        Медианная/процентильная полка PSD (Уэлч, окно 4096) усредняет вспышки
        свипа, который присутствует во всей записи, и "видит" его как полку.
        Тихая полка во времени — 10-й процентиль мощности коротких окон — берёт
        промежутки между вспышками.
        """
        n_max = int(self.cfg["env_max_s"] * fs)
        xs = np.asarray(x[:n_max] if n_max > 0 else x)
        xs = xs - np.mean(xs)                       # DC-offset SDR
        w = max(4, int(round(fs * self.cfg["burst_win_us"] * 1e-6)))
        m = len(xs) // w
        if m < 64:
            return None
        pe = np.mean(np.abs(xs[:m * w].reshape(m, w)) ** 2, axis=1)
        quiet = float(np.percentile(pe, 10.0))
        mean_p = float(np.mean(pe))
        on = pe > quiet * 10 ** (self.cfg["burst_thresh_db"] / 10.0)
        duty = float(np.mean(on))
        a = np.abs(xs)
        p50, p90 = np.percentile(a, [50.0, 90.0])
        amp_ratio = float(p90 / max(p50, 1e-30))     # Рэлей (гаусс. шум): ≈1.82
        metrics["quiet_floor_dbfs"] = round(10 * np.log10(quiet + 1e-30), 3)
        metrics["mean_power_dbfs"] = round(10 * np.log10(mean_p + 1e-30), 3)
        metrics["burst_duty"] = round(duty, 4)
        metrics["amp_p90_p50"] = round(amp_ratio, 3)

        # периодичность огибающей: линия в спектре |z|^2 и её гармоники
        P = np.abs(np.fft.rfft(pe - np.mean(pe))) ** 2
        fe = np.fft.rfftfreq(m, w / fs)
        lo = max(2, int(np.ceil(20.0 / fe[1])))      # > 20 Гц: без дрейфа АРУ
        prf = None
        line_db = 0.0
        harm = 0
        if len(P) > lo + 8:
            med = float(np.median(P[lo:])) + 1e-30
            k = lo + int(np.argmax(P[lo:]))
            line_db = float(10 * np.log10(P[k] / med))
            # грубо: может быть гармоникой — берём наименьшую частоту f0=f/h,
            # у которой линия тоже сильная
            k0 = k
            for h in (2, 3, 4):
                kk = int(round(k / h))
                if kk > lo:
                    j = kk - 2 + int(np.argmax(P[kk - 2:kk + 3]))
                    if 10 * np.log10(P[j] / med) >= line_db - 10.0:
                        k0 = j
            if 1 <= k0 < len(P) - 1:
                y0, y1, y2 = np.log(P[k0 - 1:k0 + 2] + 1e-30)
                den = y0 - 2 * y1 + y2
                delta = 0.5 * (y0 - y2) / den if abs(den) > 1e-12 else 0.0
                prf = float((k0 + max(-0.5, min(0.5, delta))) * fe[1])
            else:
                prf = float(fe[k0])
            for h in (2, 3):
                kh = int(round(h * prf / fe[1]))
                if kh + 2 < len(P):
                    if 10 * np.log10(np.max(P[kh - 2:kh + 3]) / med) >= self.cfg["env_min_line_db"]:
                        harm += 1
            metrics["env_line_db"] = round(line_db, 2)
            metrics["env_prf_hz"] = round(prf, 2)
            metrics["env_harmonics"] = harm
        return {"xs": xs, "w": w, "on": on, "duty": duty, "prf": prf,
                "line_db": line_db, "harm": harm, "amp_ratio": amp_ratio,
                "quiet": quiet}

    def _detect_swept_wideband(self, x, fs, env, metrics):
        """Пилообразный ЛЧМ, качающийся шире полосы записи.

        В полосе fs он виден как периодические вспышки по всей ширине (пролёт
        полосы за fs/|k|), поэтому траектория пика на спектрограмме не строится.
        Признаки: (1) скорость ЛЧМ k по 4-му моменту с лагом L — фаза
        z[n+2L]·z[n]·conj(z[n+L])^2 = 2π·k·L²/fs², не зависит от частоты и
        наложения (переход +fs/2 -> -fs/2 даёт сдвиг 2π·L ≡ 0); когерентность
        |Σq|/Σ|q| ≈ 1 для ЛЧМ и ≈ 0 для шума/импульсного шума/тонов с k=0;
        (2) периодичность огибающей (линия + гармоники) и импульсная статистика.
        """
        if env is None:
            return None
        xs, w, on = env["xs"], env["w"], env["on"]
        L = max(2, int(round(fs * 1e-6)))
        if len(xs) < 4 * L + 16:
            return None
        # оцениваем по отсчётам вспышек, если они есть, иначе по всей записи
        if 0.0 < env["duty"] < 0.98:
            mask = np.repeat(on, w)
            mask = np.r_[mask, np.zeros(len(xs) - len(mask), dtype=bool)]
            sel = mask[:-2 * L]
        else:
            sel = np.ones(len(xs) - 2 * L, dtype=bool)
        q = xs[2 * L:] * xs[:-2 * L] * np.conj(xs[L:-L]) ** 2
        q = q[sel]
        if len(q) < 16:
            return None
        sq = np.sum(q)
        coh = float(np.abs(sq) / (np.sum(np.abs(q)) + 1e-30))
        rate = float(np.angle(sq) * fs * fs / (2 * np.pi * L * L))
        metrics["chirp_rate_hz_s"] = round(rate, 1)
        metrics["chirp_coherence"] = round(coh, 3)
        if coh < self.cfg["chirp_min_coherence"] or abs(rate) < self.cfg["chirp_min_rate_hz_s"]:
            return None
        cross_s = fs / abs(rate)                     # время пролёта полосы записи
        periodic = (env["prf"] is not None and env["line_db"] >= self.cfg["env_min_line_db"]
                    and env["harm"] >= 1)
        impulsive = env["amp_ratio"] >= 3.0          # гаусс. шум ≈ 1.8
        if not (periodic or impulsive):
            return None
        details = {
            "sweep_rate_hz_s": round(rate, 1),
            "sweep_rate_mhz_per_us": round(rate / 1e12, 4),
            "chirp_coherence": round(coh, 3),
            "band_crossing_us": round(cross_s * 1e6, 2),
            "duty": round(env["duty"], 3),
            "amp_p90_p50": round(env["amp_ratio"], 2),
            "quiet_floor_dbfs": metrics.get("quiet_floor_dbfs"),
            "wider_than_band": False,
        }
        span = None
        if periodic:
            period = 1.0 / env["prf"]
            details["period_us"] = round(period * 1e6, 2)
            details["prf_hz"] = round(env["prf"], 2)
            details["env_line_db"] = round(env["line_db"], 1)
            details["env_harmonics"] = env["harm"]
            # пила: за период частота проходит |k|·T (с учётом обратного хода — оценка сверху)
            span = abs(rate) * period
            details["span_est_hz"] = round(span, 0)
            details["wider_than_band"] = bool(span > fs and cross_s < 0.9 * period)
        return JammerFinding(
            type="swept",
            freq_hz=None,
            bandwidth_hz=round(span, 2) if span else round(float(fs), 2),
            details=details,
        )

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
