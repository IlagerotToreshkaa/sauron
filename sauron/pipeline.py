"""Сквозной конвейер replay-анализа: загрузка -> DSP -> детекторы -> fusion -> отчёт."""

from __future__ import annotations

import numpy as np

from . import fusion, jamming, report
from .core import IQFrame
from .gnss import GnssDetector


def analyze(x: np.ndarray, fs: float, meta: dict | None = None,
            config: dict | None = None, out_dir: str | None = None,
            run_gnss: bool = True, f_if: float = 0.0,
            baseline_psd: np.ndarray | None = None,
            baseline_floor_dbfs: float | None = None,
            make_plots: bool = True) -> dict:
    """Полный анализ IQ-файла.

    Возвращает словарь с ключами: assessment, jamming, gnss, plots, verdict_txt, summary_json.
    """
    meta = dict(meta or {})
    cfg = config or {}
    fs = float(fs)
    x = np.asarray(x)
    # fs мог прийти из --fs, а не из SigMF/sidecar: фиксируем его в meta для отчёта
    if not meta.get("sample_rate_hz"):
        meta["sample_rate_hz"] = fs
    meta["n_samples"] = int(len(x))
    if fs > 0:
        meta["duration_s"] = len(x) / fs

    jam_det = jamming.JammingDetector(cfg.get("jamming"))
    jam = jam_det.detect(x, fs, baseline_psd=baseline_psd,
                         baseline_floor_dbfs=baseline_floor_dbfs)

    gnss = None
    if run_gnss:
        gnss_det = GnssDetector(cfg.get("gnss"))
        jam_types = {f.type for f in jam.get("findings", [])}
        gnss = gnss_det.detect(x, fs, f_if, jam_types=jam_types)

    assessment = fusion.assess(jam, gnss, fs, meta)

    plots = None
    if out_dir and make_plots:
        plots = report.make_plots(x, fs, jam, gnss, out_dir)

    result = {
        "assessment": assessment,
        "jamming": jam,
        "gnss": gnss,
        "plots": plots or {},
    }

    if out_dir:
        written = report.write_report(out_dir, meta, x, fs, jam, gnss,
                                      assessment, plots)
        result.update(written)
    return result


def load_and_analyze(path: str, out_dir: str | None = None, config: dict | None = None,
                     loader_kwargs: dict | None = None, run_gnss: bool = True,
                     f_if: float = 0.0, make_plots: bool = True) -> dict:
    """Загружает IQ-файл и анализирует его."""
    from . import iq_io
    loader_kwargs = loader_kwargs or {}
    x, meta = iq_io.load_iq(path, **loader_kwargs)
    meta["path"] = path
    fs = float(meta.get("sample_rate_hz") or loader_kwargs.get("fs") or 0.0)
    if fs <= 0:
        raise ValueError("Не задана частота дискретизации (sample_rate_hz). "
                         "Укажите её в SigMF или через --fs.")
    if not np.iscomplexobj(x):
        # real -> комплексный (аналитический сигнал через Hilbert-подобное преобразование)
        X = np.fft.fft(x)
        X[len(X) // 2:] = 0
        x = np.fft.ifft(X)
    return analyze(x, fs, meta, config=config, out_dir=out_dir, run_gnss=run_gnss,
                   f_if=f_if, make_plots=make_plots)
