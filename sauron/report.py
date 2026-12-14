"""Формирование отчёта: графики (Pillow), JSON-сводка, текстовый вердикт."""

from __future__ import annotations

import json
import os

import numpy as np

from . import dsp, plot
from .core import CLAIM_RU, JAMMER_RU, VERDICT_RU


def _json_default(o):
    if isinstance(o, np.floating):
        return float(o)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    return str(o)


def make_plots(x: np.ndarray, fs: float, jam: dict | None, gnss: dict | None,
               out_dir: str) -> dict:
    """Генерирует PNG-графики. Возвращает словарь {имя: путь}."""
    os.makedirs(out_dir, exist_ok=True)
    paths: dict = {}

    # PSD
    if jam is not None and "freqs" in jam:
        f = jam["freqs"]
        pdb = jam["psd_db"]
        plot.line_plot(f, pdb, os.path.join(out_dir, "psd.png"),
                       title="Спектральная плотность мощности (Welch)",
                       xlabel="Частота, Гц", ylabel="PSD, дБ")
        paths["psd"] = os.path.join(out_dir, "psd.png")

    # Спектрограмма
    t, fr, S = dsp.spectrogram(x, fs, nperseg=2048, overlap=0.5)
    Sdb = dsp.db(S)
    Sdb = Sdb - np.max(Sdb)  # нормировка к 0 дБ
    plot.heatmap(Sdb, os.path.join(out_dir, "spectrogram.png"),
                 title="Спектрограмма (нормированная, дБ)",
                 xlabel="Время, с", ylabel="Частота, Гц",
                 extent=(float(t[0]), float(t[-1]), float(fr[0]), float(fr[-1])))
    paths["spectrogram"] = os.path.join(out_dir, "spectrogram.png")

    # Временная огибающая (мощность)
    win = max(64, int(fs * 1e-3))
    p = dsp.short_time_power(x, win)
    tp = (np.arange(len(p)) * win) / fs
    plot.line_plot(tp, dsp.db(p), os.path.join(out_dir, "time_power.png"),
                   title="Огибающая мощности во времени",
                   xlabel="Время, с", ylabel="Мощность, дБ")
    paths["time_power"] = os.path.join(out_dir, "time_power.png")

    # Гистограмма амплитуд (|I| или |x|)
    mag = np.abs(x.real if np.iscomplexobj(x) else x)
    mag = mag[np.isfinite(mag)]
    plot.histogram(mag, os.path.join(out_dir, "amplitude_hist.png"), bins=64,
                   title="Гистограмма амплитуд", xlabel="Амплитуда", ylabel="Отсчётов")
    paths["amplitude_hist"] = os.path.join(out_dir, "amplitude_hist.png")

    # GNSS
    if gnss is not None:
        acq = gnss.get("metrics", {}).get("acquisition", [])
        if acq:
            prns = [a["prn"] for a in acq]
            cn0 = [a["cn0_db"] for a in acq]
            plot.bar_chart([str(p) for p in prns], cn0,
                           os.path.join(out_dir, "gnss_cn0.png"),
                           title="Оценка C/N0 по PRN (GPS L1 C/A)",
                           xlabel="PRN", ylabel="C/N0, дБ-Гц")
            paths["gnss_cn0"] = os.path.join(out_dir, "gnss_cn0.png")
            dop = [a["doppler_hz"] for a in acq]
            plot.bar_chart([str(p) for p in prns], dop,
                           os.path.join(out_dir, "gnss_doppler.png"),
                           title="Оценка Доплера по PRN",
                           xlabel="PRN", ylabel="Доплер, Гц")
            paths["gnss_doppler"] = os.path.join(out_dir, "gnss_doppler.png")
    return paths


def _verdict_text(meta: dict, assessment, jam: dict | None, gnss: dict | None) -> str:
    lines = []
    lines.append("=" * 62)
    lines.append("SAURON — replay-анализ IQ-файла (GNSS / РЭБ)")
    lines.append("=" * 62)
    src = meta.get("source", "?")
    lines.append(f"Источник: {meta.get('path', src)}")
    lines.append(f"Fs = {meta.get('sample_rate_hz', 0)/1e6:.3f} МГц | "
                 f"Fc = {meta.get('center_freq_hz')} Гц | "
                 f"длительность = {meta.get('duration_s', 0):.3f} с | "
                 f"отсчётов = {meta.get('n_samples', 0)}")
    lines.append("")
    lines.append(f"ВЕРДИКТ: {VERDICT_RU.get(assessment.verdict, assessment.verdict)}"
                 f"  [severity: {assessment.severity}]")
    lines.append("")

    if jam is not None:
        lines.append("--- Помехи / РЭБ ---")
        findings = jam.get("findings", [])
        m = jam.get("metrics", {})
        lines.append(f"  шумовая полка: {m.get('noise_floor_dbfs')} dBFS"
                     + (f" | превышение baseline: {m['elevation_db']} дБ"
                        if m.get("elevation_db") is not None else ""))
        if m.get("quiet_floor_dbfs") is not None:
            lines.append(f"  тихая полка (10-й процентиль, окна 1 мкс): "
                         f"{m['quiet_floor_dbfs']} dBFS | средняя мощность: "
                         f"{m.get('mean_power_dbfs')} dBFS | |z| p90/p50: "
                         f"{m.get('amp_p90_p50')}")
        dcr = m.get("dc_removed_db")
        if dcr is not None and dcr >= 0.0:
            lines.append(f"  DC offset приёмника (+{dcr} дБ над шумом полосы) вычтен "
                         f"до спектрального анализа — не помеха")
        dcs = m.get("dc_spike_db")
        if dcs is not None and dcs >= 8.0:
            lines.append(f"  пик на 0 Гц (+{dcs} дБ над полкой, |f| < "
                         f"{m.get('dc_exclude_hz', 0)/1e3:.0f} кГц) исключён: DC offset / "
                         f"утечка гетеродина zero-IF приёмника, не помеха")
        if not findings:
            lines.append("  помехи не обнаружены.")
        for f in findings:
            d = f.to_dict() if hasattr(f, "to_dict") else f
            name = JAMMER_RU.get(d["type"], d["type"])
            loc = f" @ {d['freq_hz']/1e6:.3f} МГц" if d.get("freq_hz") is not None else ""
            extra = ""
            if d["type"] == "broadband":
                floor = d.get("details", {}).get("floor_dbfs")
                extra = f", полка {floor} dBFS" if floor is not None else ""
            elif d["type"] in ("cw", "narrowband"):
                lv = d.get("level_total_db")
                extra = f", +{lv} дБ над шумом" if lv is not None else ""
                bw = d.get("bandwidth_hz")
                if bw:
                    extra += f", ширина {bw/1e3:.1f} кГц"
            elif d["type"] == "swept":
                det = d.get("details", {})
                if "sweep_rate_mhz_per_us" in det:
                    extra = f", ЛЧМ {det['sweep_rate_mhz_per_us']:+.3f} МГц/мкс"
                    if "period_us" in det:
                        extra += (f", период {det['period_us']:.1f} мкс"
                                  f" ({det['prf_hz']:.1f} Гц)")
                    extra += f", доля времени в полосе {det['duty']:.2f}"
                    if det.get("span_est_hz"):
                        extra += f", оценка размаха ≈ {det['span_est_hz']/1e6:.1f} МГц"
                    if det.get("wider_than_band"):
                        extra += " (шире полосы записи)"
                elif d.get("bandwidth_hz"):
                    extra = f", размах {d['bandwidth_hz']/1e3:.1f} кГц"
            elif d["type"] == "pulsed":
                det = d.get("details", {})
                if "period_s" in det:
                    extra += f", период {det['period_s']*1e3:.1f} мс"
                if "duty" in det:
                    extra += f", скважность {det['duty']:.2f}"
            lines.append(f"  - {name}{loc}{extra}")
    lines.append("")

    if gnss is not None:
        lines.append("--- GNSS / GPS-спуфинг ---")
        gm = gnss.get("metrics", {})
        n = gm.get("n_detected", 0)
        lines.append(f"  обнаружено PRN: {n} | "
                     f"разброс Доплера: {gm.get('doppler_spread_hz')} Гц | "
                     f"C/N0 max: {gm.get('cn0_max_db')} дБ-Гц")
        if gm.get("blanked_fraction"):
            lines.append(f"  до корреляции бланкировано {gm['blanked_fraction']*100:.1f}% "
                         f"отсчётов (вспышки помехи)")
        if gm.get("excised_bins"):
            lines.append(f"  до корреляции вырезано {gm['excised_bins']} бинов спектра (тоны)")
        if gm.get("jamming_active"):
            lines.append(f"  помеха активна: порог захвата C/N0 ≥ {gm.get('cn0_threshold_db')} "
                         f"дБ-Гц и пик/второй пик ≥ {gm.get('peak_ratio_threshold')}")
        for i in gnss.get("indicators", []):
            lines.append(f"  [!] {i['name']}: {i['detail']}")
        for i in gm.get("indicators_unconfirmed", []):
            lines.append(f"  [?] {i['name']} (не подтверждён при помехе): {i['detail']}")
        if not gnss.get("indicators"):
            lines.append("  признаков спуфинга не выявлено."
                         if n > 0 else "  GNSS-сигналы не обнаружены.")
    lines.append("")

    lines.append("--- Evidence ---")
    for e in assessment.evidences:
        lines.append(f"  [{e.claim}] conf={e.confidence:.2f} "
                     f"({CLAIM_RU.get(e.claim, e.claim)})")
    if assessment.notes:
        lines.append("")
        lines.append("Примечания:")
        for n in assessment.notes:
            lines.append(f"  * {n}")
    lines.append("")
    lines.append("Вывод: " + VERDICT_RU.get(assessment.verdict, assessment.verdict)
                 + ".")
    return "\n".join(lines)


def write_report(out_dir: str, meta: dict, x: np.ndarray, fs: float,
                 jam: dict | None, gnss: dict | None, assessment,
                 plots: dict | None = None) -> dict:
    os.makedirs(out_dir, exist_ok=True)
    if plots is None:
        plots = make_plots(x, fs, jam, gnss, out_dir)

    text = _verdict_text(meta, assessment, jam, gnss)
    verdict_path = os.path.join(out_dir, "verdict.txt")
    with open(verdict_path, "w", encoding="utf-8") as f:
        f.write(text + "\n")

    summary = {
        "tool": "sauron",
        "meta": {k: (None if k == "samples" else v) for k, v in meta.items()},
        "assessment": assessment.to_dict(),
        "jamming_metrics": (jam or {}).get("metrics", {}),
        "gnss_metrics": (gnss or {}).get("metrics", {}),
        "plots": {k: os.path.basename(v) for k, v in plots.items()},
    }
    json_path = os.path.join(out_dir, "summary.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2, default=_json_default)

    return {"verdict_txt": verdict_path, "summary_json": json_path, "plots": plots}
