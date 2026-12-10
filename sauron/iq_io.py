"""Загрузчики IQ-отсчётов (режим replay, docs/01 §1.8).

Поддерживаемые форматы:
  * сырой бинарник: int8/uint8/int16/uint16/int32/float32/float64,
    interleaved (I Q I Q ...) или planar (IIII... QQQQ...), little/big endian;
  * NumPy .npy (одномерный комплексный или real);
  * WAV (.wav) через stdlib wave (PCM int16 или IEEE float);
  * SigMF: .sigmf-meta (JSON) + .sigmf-data.

Отсчёты нормализуются к комплексному float64 в диапазоне примерно [-1, 1]
по разрядности АЦП (для int16 — деление на 32768 и т.д.).
"""

from __future__ import annotations

import json
import os
import wave

import numpy as np

_DTYPES = {
    "int8": np.int8,
    "uint8": np.uint8,
    "int16": np.int16,
    "uint16": np.uint16,
    "int32": np.int32,
    "float32": np.float32,
    "float64": np.float64,
}

# Отображение datatype SigMF -> (dtype, is_complex, endian)
_SIGMF_DTYPES = {
    "ci8": ("int8", True, "little"),
    "ci16": ("int16", True, "little"),
    "ci16_le": ("int16", True, "little"),
    "ci16_be": ("int16", True, "big"),
    "ci32": ("int32", True, "little"),
    "cf32": ("float32", True, "little"),
    "cf32_le": ("float32", True, "little"),
    "cf64": ("float64", True, "little"),
    "ri8": ("int8", False, "little"),
    "ri16": ("int16", False, "little"),
    "rf32": ("float32", False, "little"),
    "ru8": ("uint8", False, "little"),
}


def _to_float(a: np.ndarray, dtype: str) -> np.ndarray:
    """Нормализует целочисленные отсчёты к float в [-1, 1] по разрядности."""
    a = a.astype(np.float64)
    if dtype == "uint8":
        return (a - 127.5) / 127.5
    if dtype == "uint16":
        return (a - 32768.0) / 32768.0
    if dtype == "int8":
        return a / 128.0
    if dtype == "int16":
        return a / 32768.0
    if dtype == "int32":
        return a / 2147483648.0
    return a  # float32/float64


def load_raw(path: str, dtype: str = "int16", layout: str = "interleaved",
             is_complex: bool = True, endian: str = "little") -> np.ndarray:
    """Загружает сырой бинарный IQ-файл."""
    if dtype not in _DTYPES:
        raise ValueError(f"Неизвестный dtype '{dtype}'. Доступны: {sorted(_DTYPES)}")
    dt = np.dtype(_DTYPES[dtype])
    dt = dt.newbyteorder("<" if endian == "little" else ">")
    data = np.fromfile(path, dtype=dt)

    if is_complex:
        if layout == "planar":
            half = len(data) // 2
            i = _to_float(data[:half], dtype)
            q = _to_float(data[half:2 * half], dtype)
        elif layout == "interleaved":
            i = _to_float(data[0::2], dtype)
            q = _to_float(data[1::2], dtype)
        else:
            raise ValueError(f"Неизвестный layout '{layout}' (interleaved/planar)")
        return i + 1j * q
    return _to_float(data, dtype)


def load_npy(path: str) -> np.ndarray:
    x = np.load(path, allow_pickle=False)
    x = np.asarray(x)
    if x.dtype == np.complex64:
        x = x.astype(np.complex128)
    return x


def load_wav(path: str) -> tuple[np.ndarray, float]:
    """Возвращает (отсчёты, sample_rate). Моно/стерео -> real или complex."""
    with wave.open(path, "rb") as w:
        nch = w.getnchannels()
        sw = w.getsampwidth()
        fs = w.getframerate()
        n = w.getnframes()
        raw = w.readframes(n)
    if sw == 2:
        x = np.frombuffer(raw, dtype=np.int16).astype(np.float64) / 32768.0
    elif sw == 4:
        x = np.frombuffer(raw, dtype=np.int32).astype(np.float64) / 2147483648.0
    elif sw == 3:
        # 24-бит PCM
        a = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3)
        v = (a[:, 0].astype(np.int32) | (a[:, 1].astype(np.int32) << 8) | (a[:, 2].astype(np.int32) << 16))
        v = np.where(v >= 0x800000, v - 0x1000000, v)
        x = v.astype(np.float64) / 8388608.0
    else:
        raise ValueError(f"Неподдерживаемая разрядность WAV: {sw * 8} бит")
    if nch == 2:
        x = x.reshape(-1, 2)
        return x[:, 0] + 1j * x[:, 1], float(fs)
    return x, float(fs)


def load_sigmf(meta_path: str) -> tuple[np.ndarray, dict]:
    """Загружает SigMF: возвращает (отсчёты, метаданные core-полей)."""
    with open(meta_path, "r", encoding="utf-8") as f:
        meta = json.load(f)
    g = meta.get("global", {})
    dt = g.get("core:datatype", "cf32_le")
    if dt not in _SIGMF_DTYPES:
        raise ValueError(f"Неподдерживаемый SigMF datatype '{dt}'")
    dtype, is_complex, endian = _SIGMF_DTYPES[dt]
    data_path = meta_path
    if meta_path.endswith(".sigmf-meta"):
        data_path = meta_path[: -len(".sigmf-meta")] + ".sigmf-data"
    elif meta_path.endswith(".sigmf"):
        data_path = meta_path + ".data"
    if not os.path.exists(data_path):
        raise FileNotFoundError(f"SigMF data-файл не найден: {data_path}")
    x = load_raw(data_path, dtype=dtype, is_complex=is_complex, endian=endian)
    info = {
        "sample_rate_hz": g.get("core:sample_rate"),
        "center_freq_hz": g.get("core:frequency"),
        "datatype": dt,
    }
    return x, info


def load_iq(path: str, dtype: str = "int16", layout: str = "interleaved",
            is_complex: bool = True, endian: str = "little") -> tuple[np.ndarray, dict]:
    """Универсальная точка входа. Возвращает (отсчёты, meta-словарь)."""
    meta: dict = {}
    ext = os.path.splitext(path)[1].lower()
    if ext == ".npy":
        x = load_npy(path)
        meta["source"] = "npy"
    elif ext == ".wav":
        x, fs = load_wav(path)
        meta["sample_rate_hz"] = fs
        meta["source"] = "wav"
    elif ext in (".sigmf-meta", ".sigmf"):
        x, info = load_sigmf(path)
        meta.update(info)
        meta["source"] = "sigmf"
    else:
        x = load_raw(path, dtype=dtype, layout=layout, is_complex=is_complex, endian=endian)
        meta["source"] = "raw"
    meta["n_samples"] = int(len(x))
    meta["is_complex"] = bool(np.iscomplexobj(x))
    return x, meta


def save_iq(path: str, x: np.ndarray, dtype: str = "float32") -> None:
    """Сохраняет IQ в бинарный файл (interleaved). Используется симулятором."""
    if dtype == "int16":
        xi = np.clip(np.real(x), -1, 1) * 32767
        xq = np.clip(np.imag(x), -1, 1) * 32767
        out = np.empty(2 * len(x), dtype=np.int16)
        out[0::2] = xi.astype(np.int16)
        out[1::2] = xq.astype(np.int16)
    elif dtype == "float32":
        out = np.empty(2 * len(x), dtype=np.float32)
        out[0::2] = np.real(x).astype(np.float32)
        out[1::2] = np.imag(x).astype(np.float32)
    else:
        raise ValueError("save_iq поддерживает только int16/float32")
    out.tofile(path)
