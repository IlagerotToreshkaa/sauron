"""Графический интерфейс Sauron replay-анализатора (Tkinter + Pillow).

Запуск:  python gui.py

Позволяет: выбрать IQ-файл или сгенерировать тестовый сценарий, задать параметры
(fs, dtype, ПЧ GPS, PRN), запустить анализ и посмотреть вердикт + графики.
"""

from __future__ import annotations

import os
import threading
import traceback

import numpy as np
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext

from sauron import iq_io, pipeline, synthesize
from sauron.core import Severity

# ---------- параметры по умолчанию ----------
DTYPES = ["int16", "float32", "int8", "uint8", "int32", "float64"]
LAYOUTS = ["interleaved", "planar"]
ENDIANS = ["little", "big"]

SEVERITY_COLORS = {
    "none": "#2e7d32",
    "low": "#2e7d32",
    "medium": "#e65100",
    "high": "#c62828",
    "critical": "#b71c1c",
}


def parse_prns(text: str):
    """Разбирает строку PRN: '1-8', '1,2,3', '1 2 3', 'все'/'all'/''."""
    text = (text or "").strip().lower()
    if text in ("", "все", "all", "*"):
        return list(range(1, 33))
    out = []
    for part in text.replace(",", " ").split():
        if "-" in part:
            a, b = part.split("-", 1)
            out.extend(range(int(a), int(b) + 1))
        else:
            out.append(int(part))
    out = sorted(set(p for p in out if 1 <= p <= 32))
    return out or list(range(1, 33))


class SauronGUI:
    def __init__(self, root: tk.Tk):
        self.root = root
        root.title("Sauron — анализатор IQ (GPS-спуфинг / РЭБ)")
        root.geometry("1280x820")
        root.minsize(1000, 700)
        self._build()

    # ---------------------------------------------------------------- построение
    def _build(self):
        main = ttk.PanedWindow(self.root, orient=tk.HORIZONTAL)
        main.pack(fill=tk.BOTH, expand=True)

        left = ttk.Frame(main, padding=10)
        right = ttk.Frame(main, padding=10)
        main.add(left, weight=0)
        main.add(right, weight=1)

        self._build_inputs(left)
        self._build_results(right)
        self.status = tk.StringVar(value="Готов.")
        ttk.Label(self.root, textvariable=self.status, relief=tk.SUNKEN,
                  anchor=tk.W, padding=(8, 3)).pack(fill=tk.X, side=tk.BOTTOM)

    def _build_inputs(self, parent):
        # режим источника
        self.mode = tk.StringVar(value="gen")
        rf = ttk.LabelFrame(parent, text="Источник", padding=8)
        rf.pack(fill=tk.X, pady=(0, 8))
        ttk.Radiobutton(rf, text="Сгенерировать сценарий", variable=self.mode,
                        value="gen", command=self._toggle_mode).grid(row=0, column=0, sticky=tk.W)
        ttk.Radiobutton(rf, text="Файл IQ", variable=self.mode,
                        value="file", command=self._toggle_mode).grid(row=1, column=0, sticky=tk.W)

        self.scenario = ttk.Combobox(rf, values=synthesize.SCENARIOS, state="readonly",
                                     width=22)
        self.scenario.set("gps_spoof")
        self.scenario.grid(row=0, column=1, padx=6, sticky=tk.W)

        self.file_var = tk.StringVar()
        file_row = ttk.Frame(rf)
        file_row.grid(row=1, column=1, padx=6, sticky=tk.EW)
        ttk.Entry(file_row, textvariable=self.file_var, width=28).pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Button(file_row, text="Обзор…", width=9, command=self._browse_file).pack(side=tk.LEFT, padx=(4, 0))

        # параметры
        pf = ttk.LabelFrame(parent, text="Параметры", padding=8)
        pf.pack(fill=tk.X, pady=(0, 8))
        self.fs_var = tk.StringVar(value="5e6")
        self.if_var = tk.StringVar(value="0")
        self.dtype_var = tk.StringVar(value="int16")
        self.layout_var = tk.StringVar(value="interleaved")
        self.endian_var = tk.StringVar(value="little")
        self.real_var = tk.BooleanVar(value=False)
        self.prns_var = tk.StringVar(value="1-8")

        rows = [
            ("Частота дискр. (Гц):", self.fs_var, None),
            ("ПЧ GPS (Гц):", self.if_var, None),
            ("Тип отсчётов:", None, ("combo", self.dtype_var, DTYPES)),
            ("PRN (напр. 1-8):", self.prns_var, None),
        ]
        for i, (label, var, combo) in enumerate(rows):
            ttk.Label(pf, text=label).grid(row=i, column=0, sticky=tk.W, pady=2)
            if combo:
                _, cvar, values = combo
                ttk.Combobox(pf, textvariable=cvar, values=values, state="readonly",
                             width=12).grid(row=i, column=1, sticky=tk.W, pady=2)
            else:
                ttk.Entry(pf, textvariable=var, width=14).grid(row=i, column=1, sticky=tk.W, pady=2)

        # формат файла (только для file)
        self.ff = ttk.LabelFrame(parent, text="Формат файла", padding=8)
        self.ff.pack(fill=tk.X, pady=(0, 8))
        ttk.Checkbutton(self.ff, text="Вещественные отсчёты (не комплексные)",
                        variable=self.real_var).grid(row=0, column=0, columnspan=2, sticky=tk.W)
        ttk.Label(self.ff, text="Порядок I/Q:").grid(row=1, column=0, sticky=tk.W)
        ttk.Combobox(self.ff, textvariable=self.layout_var, values=LAYOUTS,
                     state="readonly", width=12).grid(row=1, column=1, sticky=tk.W)
        ttk.Label(self.ff, text="Endian:").grid(row=2, column=0, sticky=tk.W)
        ttk.Combobox(self.ff, textvariable=self.endian_var, values=ENDIANS,
                     state="readonly", width=12).grid(row=2, column=1, sticky=tk.W)

        # вывод
        of = ttk.LabelFrame(parent, text="Вывод", padding=8)
        of.pack(fill=tk.X, pady=(0, 8))
        self.out_var = tk.StringVar(value="")
        orow = ttk.Frame(of)
        orow.pack(fill=tk.X)
        ttk.Entry(orow, textvariable=self.out_var, width=28).pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Button(orow, text="Обзор…", width=9, command=self._browse_out).pack(side=tk.LEFT, padx=(4, 0))

        self.run_btn = ttk.Button(parent, text="▶ Анализировать", command=self._run)
        self.run_btn.pack(fill=tk.X, pady=(4, 0))

        note = ("P4 (подтверждение спуфинга) по одному IQ-файлу недостижим: "
                "максимум P3 (SUSPECTED).")
        ttk.Label(parent, text=note, wraplength=320, foreground="#666").pack(
            fill=tk.X, pady=(8, 0))

    def _build_results(self, parent):
        self.verdict_var = tk.StringVar(value="Вердикт появится здесь.")
        vf = ttk.Frame(parent)
        vf.pack(fill=tk.X, pady=(0, 8))
        self.verdict_label = ttk.Label(vf, textvariable=self.verdict_var,
                                       font=("Segoe UI", 14, "bold"), foreground="#333")
        self.verdict_label.pack(anchor=tk.W)

        nb = ttk.Notebook(parent)
        nb.pack(fill=tk.BOTH, expand=True)

        # вкладка "Вердикт"
        self.text = scrolledtext.ScrolledText(nb, wrap=tk.WORD, font=("Consolas", 10))
        nb.add(self.text, text="Вердикт")

        # вкладка "Графики"
        self.canvas = tk.Canvas(nb, bg="#f5f5f5")
        sb = ttk.Scrollbar(nb, orient=tk.VERTICAL, command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=sb.set)
        self.img_frame = ttk.Frame(self.canvas)
        self.canvas.create_window((0, 0), window=self.img_frame, anchor=tk.NW)
        self.img_frame.bind("<Configure>", lambda e: self.canvas.configure(
            scrollregion=self.canvas.bbox("all")))
        nb.add(self.canvas, text="Графики")
        sb.pack_forget()  # скроллбар появится после построения графиков

    # ---------------------------------------------------------------- действия
    def _toggle_mode(self):
        pass

    def _browse_file(self):
        p = filedialog.askopenfilename(title="Выберите IQ-файл",
                                       filetypes=[("Все IQ", "*.bin *.npy *.wav *.sigmf-meta *.raw *.dat *.cfile"),
                                                  ("Все файлы", "*.*")])
        if p:
            self.file_var.set(p)

    def _browse_out(self):
        p = filedialog.askdirectory(title="Каталог для отчёта")
        if p:
            self.out_var.set(p)

    def _run(self):
        try:
            params = self._collect_params()
        except ValueError as e:
            messagebox.showerror("Ошибка параметров", str(e))
            return
        self.run_btn.config(state=tk.DISABLED, text="Анализ…")
        self.status.set("Идёт анализ…")
        threading.Thread(target=self._worker, args=(params,), daemon=True).start()

    def _collect_params(self):
        fs = float(self.fs_var.get())
        if fs <= 0:
            raise ValueError("Частота дискретизации должна быть > 0")
        f_if = float(self.if_var.get())
        prns = parse_prns(self.prns_var.get())
        params = {
            "mode": self.mode.get(),
            "fs": fs,
            "f_if": f_if,
            "prns": prns,
            "dtype": self.dtype_var.get(),
            "layout": self.layout_var.get(),
            "endian": self.endian_var.get(),
            "is_complex": not self.real_var.get(),
            "scenario": self.scenario.get(),
            "file": self.file_var.get().strip(),
            "out": self.out_var.get().strip() or None,
        }
        if params["mode"] == "file" and not params["file"]:
            raise ValueError("Укажите IQ-файл или переключитесь на генерацию сценария.")
        return params

    def _worker(self, params):
        try:
            result = self._analyze(params)
            self.root.after(0, self._on_done, result, None)
        except Exception as e:  # noqa: BLE001
            tb = traceback.format_exc()
            self.root.after(0, self._on_done, None, (str(e), tb))

    def _analyze(self, params):
        cfg = {"gnss": {"prns": params["prns"]}}
        out = params["out"]
        if params["mode"] == "gen":
            x, meta = synthesize.synthesize(params["scenario"], fs=params["fs"],
                                            duration=0.2, seed=0)
            meta["path"] = f"scenario:{params['scenario']}"
            out = out or os.path.join(self._tmp_dir(), params["scenario"] + "_report")
            return pipeline.analyze(x, params["fs"], meta, config=cfg, out_dir=out,
                                    run_gnss=True, f_if=params["f_if"], make_plots=True)
        # file mode
        loader = {"dtype": params["dtype"], "layout": params["layout"],
                  "endian": params["endian"], "is_complex": params["is_complex"]}
        x, meta = iq_io.load_iq(params["file"], **loader)
        meta["path"] = params["file"]
        fs = float(meta.get("sample_rate_hz") or params["fs"])
        if fs <= 0:
            raise ValueError("Не задана частота дискретизации (укажите в поле).")
        if not np.iscomplexobj(x):
            X = np.fft.fft(x)
            X[len(X) // 2:] = 0
            x = np.fft.ifft(X)
        out = out or os.path.splitext(params["file"])[0] + "_report"
        return pipeline.analyze(x, fs, meta, config=cfg, out_dir=out,
                                run_gnss=True, f_if=params["f_if"], make_plots=True)

    @staticmethod
    def _tmp_dir():
        import tempfile
        return tempfile.mkdtemp(prefix="sauron_")

    # ---------------------------------------------------------------- вывод
    def _on_done(self, result, err):
        self.run_btn.config(state=tk.NORMAL, text="▶ Анализировать")
        if err is not None:
            msg, tb = err
            self.status.set("Ошибка.")
            messagebox.showerror("Ошибка анализа", msg)
            self.text.delete("1.0", tk.END)
            self.text.insert(tk.END, msg + "\n\n" + tb)
            return

        a = result["assessment"]
        color = SEVERITY_COLORS.get(a.severity, "#333")
        self.verdict_label.config(foreground=color)
        self.verdict_var.set(f"Вердикт: {a.verdict}   [severity: {a.severity}]")

        txt = ""
        if result.get("verdict_txt") and os.path.exists(result["verdict_txt"]):
            with open(result["verdict_txt"], encoding="utf-8") as f:
                txt = f.read()
        self.text.delete("1.0", tk.END)
        self.text.insert(tk.END, txt or a.verdict)

        self._show_plots(result.get("plots", {}))
        self.status.set(f"Готово. Отчёт: {os.path.dirname(result.get('verdict_txt') or '')}")

    def _show_plots(self, plots):
        for w in self.img_frame.winfo_children():
            w.destroy()
        if not plots:
            return
        from PIL import Image, ImageTk
        max_w = 1000
        for name, path in plots.items():
            if not os.path.exists(path):
                continue
            img = Image.open(path)
            if img.width > max_w:
                ratio = max_w / img.width
                img = img.resize((max_w, int(img.height * ratio)), Image.LANCZOS)
            photo = ImageTk.PhotoImage(img)
            holder = ttk.Frame(self.img_frame)
            holder.pack(pady=6, anchor=tk.W)
            ttk.Label(holder, text=name).pack(anchor=tk.W)
            lbl = ttk.Label(holder, image=photo)
            lbl.image = photo  # удержать ссылку
            lbl.pack()
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))


def main():
    root = tk.Tk()
    SauronGUI(root)
    root.mainloop()


if __name__ == "__main__":
    main()
