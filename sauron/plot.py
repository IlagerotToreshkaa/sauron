"""Отрисовка графиков на Pillow (без Matplotlib).

Реализованы: линейный график, тепловая карта (спектрограмма) с colorbar,
столбчатая диаграмма, гистограмма. Все функции пишут PNG.
"""

from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw, ImageFont

# Якорные цвета палитры "inferno".
_INFERNO = [
    (0, 0, 4), (40, 11, 84), (101, 21, 110), (159, 42, 99),
    (212, 72, 66), (245, 125, 21), (250, 193, 39), (252, 255, 164),
]

BG = (255, 255, 255)
FG = (30, 30, 30)
GRID = (225, 225, 225)
ACCENT = (0, 120, 200)


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/calibri.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for c in candidates:
        try:
            return ImageFont.truetype(c, size)
        except Exception:
            continue
    return ImageFont.load_default()


def _colormap(v: float) -> tuple[int, int, int]:
    v = max(0.0, min(1.0, v))
    f = v * (len(_INFERNO) - 1)
    i = int(f)
    frac = f - i
    if i >= len(_INFERNO) - 1:
        return _INFERNO[-1]
    a, b = _INFERNO[i], _INFERNO[i + 1]
    return tuple(int(a[j] + (b[j] - a[j]) * frac) for j in range(3))


def _fmt(v: float) -> str:
    a = abs(v)
    if a == 0:
        return "0"
    if a >= 1e6:
        return f"{v / 1e6:.1f}M"
    if a >= 1e3:
        return f"{v / 1e3:.1f}k"
    if a >= 100:
        return f"{v:.0f}"
    if a >= 1:
        return f"{v:.2f}"
    if a >= 1e-3:
        return f"{v * 1e3:.1f}m"
    return f"{v:.1e}"


def _center_text(draw, xy, s, font, fill=FG):
    box = draw.textbbox((0, 0), s, font=font)
    w, h = box[2] - box[0], box[3] - box[1]
    draw.text((xy[0] - w / 2, xy[1] - h / 2), s, font=font, fill=fill)


def _ticks(vmin: float, vmax: float, n: int = 5) -> list[float]:
    if vmax == vmin:
        return [vmin]
    step = (vmax - vmin) / max(n - 1, 1)
    return [vmin + i * step for i in range(n)]


def _draw_axes(draw, area, xmin, xmax, ymin, ymax, title, xlabel, ylabel, nticks=5):
    x0, y0, x1, y1 = area
    font = _font(11)
    font_title = _font(13)
    # рамка
    draw.rectangle([x0, y0, x1, y1], outline=FG, width=1)
    xt = _ticks(xmin, xmax, nticks)
    yt = _ticks(ymin, ymax, nticks)
    # сетка + подписи X
    for t in xt:
        px = x0 + (t - xmin) / (xmax - xmin) * (x1 - x0)
        draw.line([px, y0, px, y1], fill=GRID)
        draw.text((px, y1 + 4), _fmt(t), font=font, fill=FG, anchor="ma")
    # сетка + подписи Y
    for t in yt:
        py = y1 - (t - ymin) / (ymax - ymin) * (y1 - y0)
        draw.line([x0, py, x1, py], fill=GRID)
        draw.text((x0 - 6, py), _fmt(t), font=font, fill=FG, anchor="rm")
    if title:
        _center_text(draw, ((x0 + x1) / 2, 16), title, font_title, FG)
    if xlabel:
        _center_text(draw, ((x0 + x1) / 2, y1 + 34), xlabel, font, FG)
    if ylabel:
        draw.text((10, (y0 + y1) / 2), ylabel, font=font, fill=FG, anchor="lm")


def line_plot(xs, ys, path, title="", xlabel="", ylabel="", color=ACCENT,
              width=1200, height=440, nticks=5):
    xs = np.asarray(xs, dtype=float)
    ys = np.asarray(ys, dtype=float)
    if len(xs) == 0:
        xs = np.arange(len(ys))
    M = {"left": 78, "right": 24, "top": 34, "bottom": 64}
    img = Image.new("RGB", (width, height), BG)
    draw = ImageDraw.Draw(img)
    area = (M["left"], M["top"], width - M["right"], height - M["bottom"])
    x0, y0, x1, y1 = area
    xmin, xmax = float(np.min(xs)), float(np.max(xs))
    if xmin == xmax:
        xmax = xmin + 1
    ymin, ymax = float(np.min(ys)), float(np.max(ys))
    pad = (ymax - ymin) * 0.08 or 1.0
    ymin, ymax = ymin - pad, ymax + pad
    _draw_axes(draw, area, xmin, xmax, ymin, ymax, title, xlabel, ylabel, nticks)
    # линия
    pts = []
    for xx, yy in zip(xs, ys):
        px = x0 + (xx - xmin) / (xmax - xmin) * (x1 - x0)
        py = y1 - (yy - ymin) / (ymax - ymin) * (y1 - y0)
        pts.append((px, py))
    if len(pts) > 1:
        draw.line(pts, fill=color, width=2)
    img.save(path)


def heatmap(Z, path, title="", xlabel="", ylabel="", extent=None,
            width=1200, height=520, vmin_p=2.0, vmax_p=98.0):
    """Z: (nrows, ncols). extent=(x0,x1,y0,y1) — границы по осям."""
    Z = np.asarray(Z, dtype=float)
    nrows, ncols = Z.shape
    if extent is None:
        extent = (0.0, float(ncols), 0.0, float(nrows))
    x0e, x1e, y0e, y1e = extent
    vmin = float(np.percentile(Z, vmin_p))
    vmax = float(np.percentile(Z, vmax_p))
    if vmax <= vmin:
        vmax = vmin + 1e-9
    Zc = np.clip((Z - vmin) / (vmax - vmin), 0.0, 1.0)
    rgb = np.zeros((nrows, ncols, 3), dtype=np.uint8)
    for i in range(nrows):
        for j in range(ncols):
            rgb[i, j] = _colormap(float(Zc[i, j]))
    M = {"left": 86, "right": 66, "top": 34, "bottom": 64}
    img = Image.new("RGB", (width, height), BG)
    draw = ImageDraw.Draw(img)
    area = (M["left"], M["top"], width - M["right"], height - M["bottom"])
    ax0, ay0, ax1, ay1 = area
    small = Image.fromarray(rgb, "RGB").resize((ax1 - ax0, ay1 - ay0), Image.NEAREST)
    img.paste(small, (ax0, ay0))
    _draw_axes(draw, area, x0e, x1e, y0e, y1e, title, xlabel, ylabel, 5)
    # colorbar
    cb_x0 = ax1 + 10
    cb_x1 = ax1 + 26
    cb_y0, cb_y1 = ay0, ay1
    for yy in range(cb_y0, cb_y1 + 1):
        v = 1.0 - (yy - cb_y0) / max(cb_y1 - cb_y0, 1)
        draw.line([cb_x0, yy, cb_x1, yy], fill=_colormap(v))
    draw.rectangle([cb_x0, cb_y0, cb_x1, cb_y1], outline=FG)
    font = _font(10)
    draw.text((cb_x1 + 4, cb_y0), _fmt(vmax), font=font, fill=FG)
    draw.text((cb_x1 + 4, cb_y1 - 10), _fmt(vmin), font=font, fill=FG)
    img.save(path)


def bar_chart(labels, values, path, title="", xlabel="", ylabel="",
              width=1100, height=420, color=ACCENT):
    labels = list(labels)
    values = np.asarray(values, dtype=float)
    M = {"left": 78, "right": 24, "top": 34, "bottom": 64}
    img = Image.new("RGB", (width, height), BG)
    draw = ImageDraw.Draw(img)
    area = (M["left"], M["top"], width - M["right"], height - M["bottom"])
    x0, y0, x1, y1 = area
    ymax = float(np.max(values)) if len(values) else 0.0
    ymin = min(0.0, float(np.min(values)))
    pad = (ymax - ymin) * 0.1 or 1.0
    ymax += pad
    _draw_axes(draw, area, -0.5, len(labels) - 0.5, ymin, ymax, title, xlabel, ylabel, max(2, min(len(labels), 8)))
    n = len(labels)
    if n:
        bw = (x1 - x0) / max(n, 1) * 0.7
        for i, v in enumerate(values):
            cx = x0 + (i + 0.5) * (x1 - x0) / n
            by = y1 - (v - ymin) / (ymax - ymin) * (y1 - y0)
            ty = y1 - (0 - ymin) / (ymax - ymin) * (y1 - y0)
            draw.rectangle([cx - bw / 2, min(by, ty), cx + bw / 2, max(by, ty)], fill=color)
            draw.text((cx, by - 12), _fmt(v), font=_font(9), fill=FG, anchor="mm")
        if n <= 16:
            for i, lab in enumerate(labels):
                cx = x0 + (i + 0.5) * (x1 - x0) / n
                _center_text(draw, (cx, y1 + 14), str(lab), _font(9))
    img.save(path)


def histogram(vals, path, bins=64, title="", xlabel="", ylabel="",
              width=1100, height=420, color=ACCENT):
    vals = np.asarray(vals, dtype=float)
    vals = vals[np.isfinite(vals)]
    if len(vals) == 0:
        vals = np.array([0.0])
    counts, edges = np.histogram(vals, bins=bins)
    centers = (edges[:-1] + edges[1:]) / 2.0
    bar_chart([_fmt(c) for c in centers], counts.astype(float), path,
              title=title, xlabel=xlabel, ylabel=ylabel, width=width, height=height, color=color)
