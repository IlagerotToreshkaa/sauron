"""Интерфейс командной строки Sauron replay-анализатора."""

from __future__ import annotations

import argparse
import json
import sys

from . import gnss, pipeline, synthesize


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="analyzer.py",
        description="Sauron replay-анализатор IQ: детекция помех (РЭБ) и GPS-спуфинга.")
    sub = p.add_subparsers(dest="command", required=True)

    a = sub.add_parser("analyze", help="проанализировать IQ-файл")
    a.add_argument("file", help="путь к IQ-файлу (.bin/.npy/.wav/.sigmf-meta)")
    a.add_argument("--dtype", default="int16", choices=sorted(
        ["int8", "uint8", "int16", "uint16", "int32", "float32", "float64"]))
    a.add_argument("--layout", default="interleaved", choices=["interleaved", "planar"])
    a.add_argument("--endian", default="little", choices=["little", "big"])
    a.add_argument("--real", action="store_true", help="файл — вещественные отсчёты")
    a.add_argument("--fs", type=float, default=0.0,
                   help="частота дискретизации, Гц (если нет в SigMF)")
    a.add_argument("--fc", type=float, default=None, help="центральная частота, Гц")
    a.add_argument("--if", dest="f_if", type=float, default=0.0,
                   help="ПЧ, на которой сидит GPS в записи, Гц (default 0)")
    a.add_argument("--out", default=None, help="каталог для отчёта (default: рядом с файлом)")
    a.add_argument("--no-gps", action="store_true", help="пропустить GNSS-анализ")
    a.add_argument("--gps-prns", nargs="+", type=int, default=None,
                   help="список PRN для поиска (например: 1 2 3 4 5 6 7 8)")
    a.add_argument("--baseline", default=None,
                   help="опорный (чистый) IQ-файл для сравнения полки/спектра")
    a.add_argument("--no-plots", action="store_true", help="не строить графики")
    a.add_argument("--config", default=None, help="JSON-конфиг (jamming/gnss)")
    a.set_defaults(func=cmd_analyze)

    s = sub.add_parser("synthesize", help="сгенерировать синтетический IQ")
    s.add_argument("scenario", choices=synthesize.SCENARIOS)
    s.add_argument("--fs", type=float, default=None,
                   help="частота дискретизации, Гц (default: своя для сценария)")
    s.add_argument("--duration", type=float, default=0.2)
    s.add_argument("--seed", type=int, default=0)
    s.add_argument("--out", default="scenario.bin", help="выходной IQ-файл")
    s.add_argument("--dtype", default="int16", choices=["float32", "int16"])
    s.set_defaults(func=cmd_synthesize)

    sub.add_parser("list-scenarios", help="список сценариев").set_defaults(
        func=cmd_list_scenarios)
    sub.add_parser("selfcheck", help="проверить генератор C/A-кода").set_defaults(
        func=cmd_selfcheck)
    t = sub.add_parser("self-test", help="прогнать все сценарии и сверить с ground truth")
    t.add_argument("--out", default=None, help="каталог для отчётов (по желанию)")
    t.add_argument("--quick", action="store_true", help="меньше PRN (быстрее)")
    t.set_defaults(func=cmd_self_test)

    return p


def _load_config(path):
    if not path:
        return {}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def cmd_analyze(args):
    import os

    import numpy as np

    from . import dsp, iq_io

    out = args.out or os.path.splitext(args.file)[0] + "_report"
    loader = {
        "dtype": args.dtype, "layout": args.layout, "endian": args.endian,
        "is_complex": not args.real,
    }
    fs = args.fs
    fc = args.fc
    f_if = args.f_if
    # sidecar от `analyzer.py synthesize` — автоматически берём параметры
    sidecar = args.file + ".json"
    if os.path.exists(sidecar):
        with open(sidecar, "r", encoding="utf-8") as fh:
            sc = json.load(fh)
        if fs <= 0 and sc.get("sample_rate_hz"):
            fs = float(sc["sample_rate_hz"])
        if fc is None and sc.get("center_freq_hz"):
            fc = sc["center_freq_hz"]
        if f_if == 0.0 and sc.get("gnss_if_hz"):
            f_if = float(sc["gnss_if_hz"])
        if sc.get("dtype"):
            loader["dtype"] = sc["dtype"]

    cfg = _load_config(args.config)
    if args.gps_prns:
        cfg.setdefault("gnss", {})["prns"] = args.gps_prns

    baseline_psd = None
    if args.baseline:
        bx, bmeta = iq_io.load_iq(args.baseline, **loader)
        bfs = float(bmeta.get("sample_rate_hz") or fs or 0.0)
        _, baseline_psd = dsp.welch_psd(bx, bfs)

    x, meta = iq_io.load_iq(args.file, **loader)
    meta["path"] = args.file
    fs = float(meta.get("sample_rate_hz") or fs or 0.0)
    if fs <= 0:
        raise ValueError("Не задана частота дискретизации (--fs или SigMF core:sample_rate).")
    if fc is not None:
        meta["center_freq_hz"] = fc
    if not np.iscomplexobj(x):
        X = np.fft.fft(x)
        X[len(X) // 2:] = 0
        x = np.fft.ifft(X)

    res = pipeline.analyze(
        x, fs, meta, config=cfg, out_dir=out,
        run_gnss=not args.no_gps, f_if=f_if,
        make_plots=not args.no_plots, baseline_psd=baseline_psd)
    print_verdict(res)


def print_verdict(res):
    a = res["assessment"]
    print()
    print(f"ВЕРДИКТ: {a.verdict}  [severity: {a.severity}]")
    if res.get("verdict_txt"):
        print(f"Подробный отчёт: {res['verdict_txt']}")
    if res.get("summary_json"):
        print(f"JSON-сводка: {res['summary_json']}")


def cmd_synthesize(args):
    x, meta = synthesize.synthesize(args.scenario, fs=args.fs,
                                    duration=args.duration, seed=args.seed)
    side = synthesize.write_scenario(args.out, x, meta, dtype=args.dtype)
    print(f"Записано: {args.out} (+ {side})")
    print(f"Сценарий: {args.scenario} | threats: {meta['ground_truth']['threats']}")


def cmd_list_scenarios(args):
    print("Сценарии:", ", ".join(synthesize.SCENARIOS))


def cmd_selfcheck(args):
    ok = gnss.selfcheck_codes()
    print("C/A-код самопроверка:", "OK" if ok else "FAIL")
    sys.exit(0 if ok else 1)


def cmd_self_test(args):
    results = []
    prns = list(range(1, 9))
    for scenario in synthesize.SCENARIOS:
        is_gps = scenario.startswith("gps_")
        x, meta = synthesize.synthesize(scenario, duration=0.2, seed=0)
        cfg = {"gnss": {"prns": prns, "ms": 20}} if is_gps else {}
        res = pipeline.analyze(x, meta["sample_rate_hz"], meta, config=cfg,
                               run_gnss=is_gps, f_if=synthesize.GNSS_IF,
                               make_plots=False)
        ok, note = _check(scenario, res)
        a = res["assessment"]
        results.append((scenario, ok, note, a.verdict, a.severity))
        print(f"[{'OK ' if ok else 'FAIL'}] {scenario:14s} -> "
              f"verdict={a.verdict:30s} severity={a.severity:8s} {note}")

    passed = sum(1 for r in results if r[1])
    print(f"\nИтог: {passed}/{len(results)} сценариев прошли.")
    sys.exit(0 if passed == len(results) else 1)


def _check(scenario, res):
    jam = res["jamming"]
    gnss = res["gnss"]
    a = res["assessment"]
    jtypes = {f.type for f in jam["findings"]}
    primary = {
        "cw": "cw", "narrowband": "narrowband", "broadband": "broadband",
        "swept": "swept", "pulsed": "pulsed",
    }
    if scenario in primary:
        p = primary[scenario]
        extra = sorted(jtypes - {p})
        return (p in jtypes, f"jamming={sorted(jtypes)}" + (f" (extra: {extra})" if extra else ""))

    if scenario in ("clean", "clean_dc"):
        return (len(jtypes) == 0 and a.verdict == "CLEAR",
                f"jamming={sorted(jtypes)}, dc_spike="
                f"{jam['metrics'].get('dc_spike_db')} дБ")

    if scenario == "gps_authentic":
        n = gnss["metrics"]["n_detected"]
        spoof = "GNSS_SPOOFING" in a.verdict or bool(gnss["indicators"])
        return (n >= 3 and not spoof, f"PRN={n}, spoof={spoof}")

    if scenario == "gps_spoof":
        return ("GNSS_SPOOFING_SUSPECTED" in a.verdict,
                f"score={gnss['metrics'].get('spoof_score')}, "
                f"ind={[i['name'] for i in gnss['indicators']]}")

    if scenario == "gps_jammed":
        n = gnss["metrics"]["n_detected"]
        spoof = "GNSS_SPOOFING" in a.verdict or bool(gnss["indicators"])
        return ("cw" in jtypes and n >= 3 and not spoof,
                f"jamming={sorted(jtypes)}, PRN={n}, spoof={spoof}")

    if scenario == "gps_swept_wideband":
        n = gnss["metrics"]["n_detected"]
        spoof = "SPOOF" in a.verdict or bool(gnss["indicators"])
        sw = next((f for f in jam["findings"] if f.type == "swept"), None)
        det = sw.details if sw is not None else {}
        rate_ok = abs(det.get("sweep_rate_mhz_per_us", 0) - 0.2) < 0.02
        per_ok = abs(det.get("period_us", 0) - 165.0) < 3.0
        return (sw is not None and rate_ok and per_ok and not spoof and n >= 3,
                f"jamming={sorted(jtypes)}, rate={det.get('sweep_rate_mhz_per_us')} МГц/мкс, "
                f"T={det.get('period_us')} мкс, PRN={n}, spoof={spoof}")
    return (False, "unknown")


def main(argv=None):
    args = _build_parser().parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
