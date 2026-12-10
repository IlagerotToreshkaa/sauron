#!/usr/bin/env python3
"""Generate architecture diagrams for the Sauron documentation.

Pure stdlib SVG generation. PNG rendering is done separately with a headless
browser so the repository does not depend on a Python imaging stack.
"""
from __future__ import annotations

from html import escape
from pathlib import Path

OUT = Path(__file__).resolve().parents[2] / "docs" / "diagrams"
OUT.mkdir(parents=True, exist_ok=True)

INK = "#14213D"
MUTED = "#5B6785"
LINE = "#C9D2E3"
PANEL = "#FFFFFF"
BG = "#F5F7FB"
NAVY = "#16324F"
TEAL = "#0F766E"
BLUE = "#1D4ED8"
AMBER = "#B45309"
RED = "#B91C1C"
PURPLE = "#6D28D9"
GREEN = "#15803D"
SOFT = "#EEF2F8"


def esc(value: str) -> str:
    return escape(value, quote=True)


class SVG:
    def __init__(self, width: int, height: int):
        self.width = width
        self.height = height
        self.parts: list[str] = []
        self.parts.append(
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}" role="img">'
        )
        self.parts.append(
            """<defs>
  <filter id="shadow" x="-8%" y="-8%" width="116%" height="116%">
    <feDropShadow dx="0" dy="2" stdDeviation="4" flood-color="#0f172a" flood-opacity="0.10"/>
  </filter>
  <marker id="arrow" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
    <path d="M 0 0 L 10 5 L 0 10 z" fill="#64748B"/>
  </marker>
  <marker id="arrow-teal" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
    <path d="M 0 0 L 10 5 L 0 10 z" fill="#0F766E"/>
  </marker>
  <marker id="arrow-purple" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
    <path d="M 0 0 L 10 5 L 0 10 z" fill="#6D28D9"/>
  </marker>
</defs>"""
        )

    def rect(self, x, y, w, h, fill=PANEL, stroke=LINE, rx=12, sw=1.4, shadow=False, dash=None):
        extra = ' filter="url(#shadow)"' if shadow else ""
        dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
        self.parts.append(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{dash_attr}{extra}/>'
        )

    def line(self, x1, y1, x2, y2, stroke=LINE, sw=1.5, dash=None, marker=None, marker_start=None):
        attrs = [
            f'x1="{x1}"', f'y1="{y1}"', f'x2="{x2}"', f'y2="{y2}"',
            f'stroke="{stroke}"', f'stroke-width="{sw}"', 'fill="none"',
        ]
        if dash:
            attrs.append(f'stroke-dasharray="{dash}"')
        if marker:
            attrs.append(f'marker-end="url(#{marker})"')
        if marker_start:
            attrs.append(f'marker-start="url(#{marker_start})"')
        self.parts.append(f'<line {" ".join(attrs)}/>')

    def path(self, d, stroke=LINE, sw=1.8, dash=None, marker=None, fill="none"):
        attrs = [f'd="{d}"', f'stroke="{stroke}"', f'stroke-width="{sw}"', f'fill="{fill}"']
        if dash:
            attrs.append(f'stroke-dasharray="{dash}"')
        if marker:
            attrs.append(f'marker-end="url(#{marker})"')
        self.parts.append(f'<path {" ".join(attrs)}/>')

    def text(self, x, y, value, size=12, weight=400, fill=INK, anchor="start", family="Segoe UI, Arial, sans-serif", opacity=1.0, letter_spacing=None):
        attrs = [
            f'x="{x}"', f'y="{y}"', f'font-family="{family}"', f'font-size="{size}"',
            f'font-weight="{weight}"', f'fill="{fill}"', f'text-anchor="{anchor}"',
        ]
        if opacity != 1.0:
            attrs.append(f'opacity="{opacity}"')
        if letter_spacing:
            attrs.append(f'letter-spacing="{letter_spacing}"')
        self.parts.append(f'<text {" ".join(attrs)}>{esc(value)}</text>')

    def lines(self, x, y, values, size=11, weight=400, fill=INK, line_height=None, anchor="start", family="Segoe UI, Arial, sans-serif", opacity=1.0):
        line_height = line_height or int(size * 1.35)
        for i, value in enumerate(values):
            self.text(x, y + i * line_height, value, size=size, weight=weight, fill=fill, anchor=anchor, family=family, opacity=opacity)

    def circle_num(self, x, y, num, fill=NAVY, r=13, size=12):
        self.parts.append(f'<circle cx="{x}" cy="{y}" r="{r}" fill="{fill}"/>')
        self.text(x, y + 4.2, str(num), size=size, weight=700, fill="#FFFFFF", anchor="middle")

    def badge(self, x, y, label, fill="#FEF3C7", stroke="#F59E0B", color="#92400E", size=11, pad_x=10, h=24):
        # Approximate width; the labels are short in these diagrams.
        w = max(46, int(len(label) * size * 0.56) + 2 * pad_x)
        self.rect(x, y, w, h, fill=fill, stroke=stroke, rx=12, sw=1.0)
        self.text(x + w / 2, y + h / 2 + 4, label, size=size, weight=600, fill=color, anchor="middle")
        return w

    def finish(self, path: Path):
        self.parts.append("</svg>")
        path.write_text("\n".join(self.parts), encoding="utf-8")


def section(svg: SVG, y: int, num: int, title: str, subtitle: str = ""):
    svg.circle_num(54, y - 4, num)
    svg.text(78, y + 2, title, size=14, weight=700, fill=NAVY, letter_spacing="0.6")
    if subtitle:
        svg.text(78, y + 18, subtitle, size=10.5, fill=MUTED)


def chain_box(svg: SVG, x, y, w, h, title, subtitle, accent=NAVY, fill=PANEL):
    svg.rect(x, y, w, h, fill=fill, stroke=LINE, rx=9, sw=1.2, shadow=True)
    svg.parts.append(f'<rect x="{x}" y="{y}" width="5" height="{h}" rx="2.5" fill="{accent}"/>')
    svg.text(x + 15, y + 20, title, size=12, weight=700, fill=INK)
    if subtitle:
        svg.lines(x + 15, y + 37, subtitle, size=10.2, fill=MUTED, line_height=13)


def architecture():
    W, H = 2200, 1640
    s = SVG(W, H)
    s.rect(0, 0, W, H, fill=BG, stroke=BG, rx=0, sw=0)
    s.text(48, 48, "Multi-Band RF Threat Detection System", size=30, weight=700, fill=NAVY)
    s.text(50, 78, "Пассивная архитектура • последовательное сканирование • разделение обнаружения, оценки и подтверждения", size=13.5, fill=MUTED)
    s.badge(1772, 28, "PHASE 1 · ARCHITECTURE", fill="#E0F2FE", stroke="#38BDF8", color="#075985", size=12, pad_x=14, h=30)

    # ---------------- 1. RF frontends ----------------
    section(s, 124, 1, "RF-ФРОНТЕНДЫ", "только приём; никаких TX-цепей и методов передачи")
    panels = [
        dict(x=40, w=500, title="Ku-band", freq="12–18 ГГц", meta="6 ГГц · 167 плиток × 40 МГц", color=TEAL),
        dict(x=560, w=500, title="K-band", freq="18–27 ГГц", meta="9 ГГц · 250 плиток · 24 ГГц priority", color=BLUE),
        dict(x=1080, w=450, title="ISM 2.4 GHz", freq="2400–2483.5 МГц", meta="83.5 МГц · 3 плитки", color=AMBER),
        dict(x=1550, w=610, title="GNSS L-band", freq="GPS · Galileo · GLONASS · BeiDou", meta="8 частотных окон + внешний приёмник", color=PURPLE),
    ]
    for p in panels:
        s.rect(p["x"], 150, p["w"], 360, fill=PANEL, stroke=LINE, rx=14, sw=1.4, shadow=True)
        s.parts.append(f'<rect x="{p["x"]}" y="150" width="{p["w"]}" height="7" rx="3.5" fill="{p["color"]}"/>')
        s.text(p["x"] + 20, 182, p["title"], size=17, weight=700, fill=INK)
        s.text(p["x"] + 20, 204, p["freq"], size=11.5, weight=600, fill=p["color"])
        s.text(p["x"] + 20, 222, p["meta"], size=10.2, fill=MUTED)

    # Ku chain
    x, w = 60, 460
    chain_box(s, x, 240, w, 54, "Антенна 12–18 ГГц", ["рупор / широкополосная; горизонтальная и вертикальная поляризация"], TEAL)
    s.line(x + w / 2, 294, x + w / 2, 310, marker="arrow")
    chain_box(s, x, 310, w, 54, "LNA + limiter + BPF", ["NF цели < 2 дБ; защита входа; подавление вне полосы"], TEAL)
    s.line(x + w / 2, 364, x + w / 2, 380, marker="arrow")
    chain_box(s, x, 380, w, 58, "Downconverter → IF 3.5 ГГц", ["LO 8.5–14.5 ГГц; image 5–11 ГГц вне Ku; gain/ATT"], TEAL)
    s.line(x + w / 2, 438, x + w / 2, 454, marker="arrow")
    chain_box(s, x, 454, w, 42, "SDR RX: 40 МГц IBW · 50 Msps", ["проверка LO lock, NF, image rejection"], TEAL)

    # K chain
    x, w = 580, 460
    chain_box(s, x, 240, w, 54, "Антенна 18–27 ГГц", ["рупор / линзовая; 24 ГГц внутри K, не отдельный диапазон"], BLUE)
    s.line(x + w / 2, 294, x + w / 2, 310, marker="arrow")
    chain_box(s, x, 310, w, 58, "LNA + limiter + YIG tracking", ["подавление зеркала ≥ 45 дБ; защита от перегрузки"], BLUE)
    s.line(x + w / 2, 368, x + w / 2, 384, marker="arrow")
    chain_box(s, x, 384, w, 58, "Downconverter → IF 3.5 ГГц", ["LO 14.5–23.5 ГГц; image 11–20 ГГц требует YIG/BPF"], BLUE)
    s.line(x + w / 2, 442, x + w / 2, 458, marker="arrow")
    chain_box(s, x, 458, w, 38, "SDR RX: 40 МГц IBW · 50 Msps", [], BLUE)
    s.badge(842, 196, "24.0–24.25 GHz priority", fill="#FEF3C7", stroke="#F59E0B", color="#92400E", size=10)

    # 2.4 chain
    x, w = 1100, 410
    chain_box(s, x, 240, w, 54, "Антенна 2.4 ГГц", ["omni / направленная; вертикальная поляризация"], AMBER)
    s.line(x + w / 2, 294, x + w / 2, 310, marker="arrow")
    chain_box(s, x, 310, w, 58, "BPF 2400–2500 + LNA + ATT", ["защита от Wi-Fi перегрузки; step attenuator 0–31 дБ"], AMBER)
    s.line(x + w / 2, 368, x + w / 2, 384, marker="arrow")
    chain_box(s, x, 384, w, 58, "SDR RX direct", ["40 МГц IBW / 50 Msps; 3 плитки на 83.5 МГц"], AMBER)
    s.line(x + w / 2, 442, x + w / 2, 458, marker="arrow")
    chain_box(s, x, 458, w, 38, "Калибровка: power / NF / image", [], AMBER)

    # GNSS chain
    x, w = 1570, 570
    chain_box(s, x, 240, w, 50, "Активная многодиапазонная антенна", ["L1 / L2 / L5; bias tee 3.3–5 В; limiter"], PURPLE)
    s.line(x + w / 2, 290, x + w / 2, 304, marker="arrow")
    chain_box(s, x, 304, w, 46, "Splitter + DC block", ["один RF-вход → приёмник и SDR-монитор"], PURPLE)
    s.line(x + w / 2, 350, x + w / 2, 362, marker="arrow")
    # branch row
    s.rect(x, 362, 270, 96, fill="#F5F3FF", stroke="#DDD6FE", rx=9, sw=1.0)
    s.text(x + 14, 382, "Внешний GNSS-приёмник", size=11.5, weight=700, fill=PURPLE)
    s.lines(x + 14, 399, ["UBX / NMEA / PPS", "PVT, C/N0, SAT, RAWX", "не является эталоном истины"], size=10, fill=MUTED, line_height=13)
    s.rect(x + 300, 362, 270, 96, fill="#F5F3FF", stroke="#DDD6FE", rx=9, sw=1.0)
    s.text(x + 314, 382, "SDR-монитор GNSS", size=11.5, weight=700, fill=PURPLE)
    s.lines(x + 314, 399, ["BPF/LNA 1160–1300 МГц", "BPF/LNA 1550–1620 МГц", "8 окон × 20–40 МГц"], size=10, fill=MUTED, line_height=13)
    s.line(x + 135, 458, x + 135, 470, marker="arrow")
    s.line(x + 435, 458, x + 435, 470, marker="arrow")
    s.rect(x, 470, 270, 34, fill="#F5F3FF", stroke="#DDD6FE", rx=8)
    s.text(x + 135, 491, "GNSS spoofing detector", size=11.5, weight=700, fill=PURPLE, anchor="middle")
    s.rect(x + 300, 470, 270, 34, fill="#F5F3FF", stroke="#DDD6FE", rx=8)
    s.text(x + 435, 491, "GNSS jamming detector", size=11.5, weight=700, fill=PURPLE, anchor="middle")

    # ---------------- 2. SDR abstraction ----------------
    section(s, 556, 2, "SDR-АБСТРАКЦИЯ И ПОДТВЕРЖДЕНИЕ ВОЗМОЖНОСТЕЙ", "заявленная частота ≠ подтверждённое покрытие")
    # one clean connector rather than four lines crossing the section header
    s.line(1100, 510, 1100, 578, stroke="#94A3B8", marker="arrow")
    s.text(1110, 540, "IQ: 4 RF-тракта", size=9.5, fill=MUTED)
    s.rect(40, 582, 690, 150, fill=PANEL, stroke=LINE, rx=14, shadow=True)
    s.text(60, 610, "SDRDevice (ABC, RX-only)", size=15, weight=700, fill=INK)
    s.lines(60, 632, ["UHD · SoapySDR · HackRF · RTL-SDR · SimulatedSDR"], size=11, fill=MUTED)
    s.lines(60, 656, [
        "open() · capabilities() · configure_rx() · read() · health() · close()",
        "TX-методы отсутствуют по дизайну; TX-потоки не создаются",
    ], size=10.5, fill=INK, line_height=17)
    s.badge(60, 700, "PASSIVE ONLY", fill="#ECFDF5", stroke="#10B981", color="#047857", size=10)

    s.rect(750, 582, 690, 150, fill=PANEL, stroke=LINE, rx=14, shadow=True)
    s.text(770, 610, "Capability Registry + Coverage Attestation", size=15, weight=700, fill=INK)
    s.lines(770, 632, [
        "TUNED_UNVERIFIED  →  VERIFIED / PARTIAL / FAILED",
        "readback LO · noise floor · image rejection · NF · sample rate · LO lock",
        "attestation = hash(serial, calibration_id, tiles, measurements, valid_until)",
    ], size=10.5, fill=INK, line_height=17)
    s.badge(770, 700, "center_freq != coverage", fill="#FEF2F2", stroke="#F87171", color="#991B1B", size=10)

    s.rect(1470, 582, 690, 150, fill=PANEL, stroke=LINE, rx=14, shadow=True)
    s.text(1490, 610, "Calibration Manager + Health Monitor", size=15, weight=700, fill=INK)
    s.lines(1490, 632, [
        "профиль на диапазон: gain / NF / image / frequency response",
        "LO lock · температура · перегрузка · DC offset · IQ imbalance",
        "10 MHz / PPS: общая шкала времени для SDR и GNSS-приёмника",
    ], size=10.5, fill=INK, line_height=17)
    s.badge(1490, 700, "per-band calibration", fill="#EFF6FF", stroke="#60A5FA", color="#1E40AF", size=10)

    # section 2 -> section 3
    s.line(1100, 732, 1100, 804, stroke="#94A3B8", marker="arrow")
    s.text(1110, 758, "scan jobs", size=9.5, fill=MUTED)

    # ---------------- 3. scan control ----------------
    section(s, 782, 3, "ЦЕНТРАЛИЗОВАННОЕ УПРАВЛЕНИЕ СКАНИРОВАНИЕМ", "адаптивность без голодания диапазонов")
    s.rect(40, 808, 2120, 150, fill=PANEL, stroke=LINE, rx=14, shadow=True)
    boxes = [
        (62, "Planner / WFQ", ["mandatory + priority", "24 GHz и retry — в очередь", "weighted fair queuing"], BLUE),
        (482, "Cycle Budget", ["цель ≤ 15 с", "retry ≤ 20% цикла", "token bucket"], AMBER),
        (902, "Acquisition FSM", ["INIT → HEALTH → CONFIG", "→ ATTEST → SCAN → LOOP", "timeout / degrade"], TEAL),
        (1322, "DSP Worker Pool", ["FFT / PSD / features", "bounded queues", "drop IQ, keep metadata"], PURPLE),
        (1742, "Band Journals", ["свой журнал на диапазон", "JSONL + SQLite", "event provenance"], GREEN),
    ]
    for bx, title, lines, color in boxes:
        s.rect(bx, 826, 390, 112, fill="#FAFBFE", stroke=LINE, rx=10)
        s.parts.append(f'<rect x="{bx}" y="826" width="5" height="112" rx="2.5" fill="{color}"/>')
        s.text(bx + 18, 850, title, size=13, weight=700, fill=INK)
        s.lines(bx + 18, 872, lines, size=10.2, fill=MUTED, line_height=14)
    for ax in (452, 872, 1292, 1712):
        s.line(ax, 882, ax + 30, 882, marker="arrow")

    # section 3 -> section 4
    s.line(1100, 958, 1100, 1030, stroke="#94A3B8", marker="arrow")
    s.text(1110, 986, "band pipelines", size=9.5, fill=MUTED)

    # ---------------- 4. per-band lanes ----------------
    section(s, 1008, 4, "НЕЗАВИСИМЫЕ ТРАКТЫ ДИАПАЗОНОВ", "свои FFT, фильтры, пороги, ML-модель и журнал")
    lanes = [
        dict(x=40, w=500, title="Ku-band", sub="ku_jamming_v1", color=TEAL, det="Ku Jamming", extra="RF Spoofing Indicator"),
        dict(x=560, w=500, title="K-band", sub="k_jamming_v1 · k24_priority_v1", color=BLUE, det="K Jamming", extra="RF Spoofing Indicator"),
        dict(x=1080, w=450, title="ISM 2.4 GHz", sub="ism24_jamming_v1", color=AMBER, det="2.4 Jamming", extra="RF Spoofing Indicator"),
        dict(x=1550, w=610, title="GNSS L-band", sub="gnss_jamming_v1 · gnss_spoofing_v1", color=PURPLE, det="GNSS Jamming", extra="GNSS Spoofing"),
    ]
    for lane in lanes:
        x, w = lane["x"], lane["w"]
        s.rect(x, 1034, w, 250, fill=PANEL, stroke=LINE, rx=14, shadow=True)
        s.parts.append(f'<rect x="{x}" y="1034" width="{w}" height="6" rx="3" fill="{lane["color"]}"/>')
        s.text(x + 18, 1062, lane["title"], size=16, weight=700, fill=INK)
        s.text(x + 18, 1080, lane["sub"], size=10, fill=lane["color"])
        # FFT -> features
        s.rect(x + 18, 1094, w - 36, 38, fill="#FAFBFE", stroke=LINE, rx=8)
        s.text(x + 30, 1118, "FFT/PSD + фильтры", size=11.5, weight=600, fill=INK)
        s.text(x + w - 30, 1118, "NFFT · window · overlap", size=9.5, fill=MUTED, anchor="end")
        # features
        s.rect(x + 18, 1140, w - 36, 38, fill="#FAFBFE", stroke=LINE, rx=8)
        s.text(x + 30, 1164, "Спектральные признаки", size=11.5, weight=600, fill=INK)
        s.text(x + w - 30, 1164, "CFAR · occupancy · flatness · persistence", size=9.2, fill=MUTED, anchor="end")
        # detectors
        dw = (w - 46) / 2
        s.rect(x + 18, 1186, dw, 44, fill="#FFF7ED", stroke="#FED7AA", rx=8)
        s.text(x + 18 + dw / 2, 1204, lane["det"], size=10.5, weight=700, fill=AMBER, anchor="middle")
        s.text(x + 18 + dw / 2, 1220, "порог Pfa свой", size=9.2, fill=MUTED, anchor="middle")
        s.rect(x + 28 + dw, 1186, dw, 44, fill="#F5F3FF", stroke="#DDD6FE", rx=8)
        s.text(x + 28 + dw + dw / 2, 1204, lane["extra"], size=10.5, weight=700, fill=PURPLE, anchor="middle")
        s.text(x + 28 + dw + dw / 2, 1220, "никогда не подтверждает один", size=9.2, fill=MUTED, anchor="middle")
        # ML + journal
        s.rect(x + 18, 1238, (w - 46) * 0.58, 34, fill="#F0FDF4", stroke="#BBF7D0", rx=8)
        s.text(x + 30, 1260, "ML-модель диапазона", size=10.5, weight=600, fill=GREEN)
        s.rect(x + 28 + (w - 46) * 0.58, 1238, (w - 46) * 0.42, 34, fill="#F8FAFC", stroke=LINE, rx=8)
        s.text(x + 40 + (w - 46) * 0.58, 1260, "журнал", size=10.5, weight=600, fill=MUTED)
        s.line(x + w / 2, 1284, x + w / 2, 1296, stroke="#94A3B8", marker="arrow")

    # ---------------- 5. fusion ----------------
    section(s, 1314, 5, "ОБЪЕДИНЕНИЕ, ХРАНЕНИЕ, ИНТЕРФЕЙС", "доказательства, а не одиночные измерения")
    s.rect(40, 1340, 650, 198, fill=PANEL, stroke=LINE, rx=14, shadow=True)
    s.text(60, 1368, "Fusion Engine", size=16, weight=700, fill=INK)
    s.lines(60, 1392, [
        "группировка evidence по диапазону, времени и типу",
        "правила подтверждения: ≥ 2 независимые группы + persistence",
        "гистерезис · контр-доказательства · confidence tiers",
        "никогда не повышает tier из одного spectral change",
    ], size=10.5, fill=INK, line_height=18)
    s.badge(60, 1488, "S0 → S4 · P1 → P4", fill="#EFF6FF", stroke="#60A5FA", color="#1E40AF", size=10)

    s.rect(710, 1340, 470, 198, fill=PANEL, stroke=LINE, rx=14, shadow=True)
    s.text(730, 1368, "Event Manager", size=16, weight=700, fill=INK)
    s.lines(730, 1392, [
        "OPEN → ACK → RESOLVED",
        "dedup / suppression window",
        "operator review для CONFIRMED",
        "audit trail и provenance",
    ], size=10.5, fill=INK, line_height=18)

    s.rect(1200, 1340, 450, 198, fill=PANEL, stroke=LINE, rx=14, shadow=True)
    s.text(1220, 1368, "SQLite (WAL)", size=16, weight=700, fill=INK)
    s.lines(1220, 1392, [
        "scan_cycles · band_scans · detections",
        "evidence · threat_events",
        "gnss_measurements · hardware_health",
        "calibrations · coverage_attestations",
    ], size=10.5, fill=INK, line_height=18)
    s.text(1220, 1510, "IQ-фрагменты: SigMF/NumPy-файлы", size=9.8, fill=MUTED)

    s.rect(1670, 1340, 490, 198, fill=PANEL, stroke=LINE, rx=14, shadow=True)
    s.text(1690, 1368, "PyQt6 + PyQtGraph", size=16, weight=700, fill=INK)
    s.lines(1690, 1392, [
        "spectrum + baseline + CFAR threshold",
        "waterfall · band status · coverage",
        "event table с evidence и tier",
        "GNSS skyplot · health · simulation",
    ], size=10.5, fill=INK, line_height=18)

    # one evidence bus to fusion, kept clear of the section header
    s.line(1100, 1284, 1100, 1336, stroke="#94A3B8", marker="arrow")
    s.text(1110, 1312, "evidence", size=9.5, fill=MUTED)
    s.text(60, 1514, "вход: GNSS PVT / C/N0 / PPS от внешнего приёмника", size=9.5, fill=PURPLE)

    # ---------------- simulation strip ----------------
    s.rect(40, 1552, 2120, 62, fill="#ECFDF5", stroke="#A7F3D0", rx=12, sw=1.2)
    s.text(60, 1578, "SIMULATION MODE", size=12, weight=700, fill=GREEN)
    s.text(210, 1578, "синтетический IQ · scenario player · simulated GNSS receiver · ground truth → те же интерфейсы SDR/GNSS; CI и демо без hardware", size=10.8, fill="#065F46")
    s.text(60, 1600, "→ подключается через те же SDRDevice / GNSSReceiver интерфейсы; алгоритмы и пороги не меняются", size=9.5, fill=GREEN)

    s.finish(OUT / "system_architecture.svg")


def scan_cycle():
    W, H = 2100, 980
    s = SVG(W, H)
    s.rect(0, 0, W, H, fill=BG, stroke=BG, rx=0, sw=0)
    s.text(48, 50, "Последовательный цикл сканирования", size=28, weight=700, fill=NAVY)
    s.text(50, 80, "Базовый бюджет для USRP B210: 40 МГц плитки, 50 Msps, 10% перекрытие; цель ≤ 15 с на цикл", size=12.5, fill=MUTED)
    s.badge(1770, 30, "REFERENCE CONFIG", fill="#E0F2FE", stroke="#38BDF8", color="#075985", size=11, pad_x=12)

    # Gantt geometry
    x0, x1 = 290, 1960
    total = 14.0
    def tx(t):
        return x0 + (x1 - x0) * t / total

    s.text(60, 132, "Секунды", size=11, weight=600, fill=MUTED)
    for t in range(0, 15):
        x = tx(t)
        s.line(x, 145, x, 610, stroke="#E2E8F0", sw=1)
        s.text(x, 165, str(t), size=10, fill=MUTED, anchor="middle")

    rows = [
        ("Ku 12–18 ГГц", 0.0, 3.34, TEAL, "167 × 20 мс"),
        ("24 GHz priority", 3.34, 0.35, AMBER, "7 × 50 мс"),
        ("K 18–27 ГГц", 3.69, 5.00, BLUE, "250 × 20 мс"),
        ("ISM 2.4 GHz", 8.69, 0.06, "#D97706", "3 × 20 мс"),
        ("GNSS L-band", 8.75, 0.80, PURPLE, "8 × 100 мс"),
        ("Tuning / LO settle", 9.55, 2.14, "#64748B", "428 × 5 мс"),
        ("Retry reserve", 11.69, 2.31, "#DC2626", "20% · token bucket"),
    ]
    y = 205
    for name, start, dur, color, note in rows:
        s.text(60, y + 23, name, size=12.5, weight=700, fill=INK)
        s.text(60, y + 41, note, size=9.8, fill=MUTED)
        s.rect(tx(start), y, max(3, tx(start + dur) - tx(start)), 34, fill=color, stroke=color, rx=7, sw=0)
        label = f"{dur:.2f} с"
        if tx(start + dur) - tx(start) > 90:
            s.text(tx(start) + 10, y + 22, label, size=10.5, weight=700, fill="#FFFFFF")
        else:
            s.text(tx(start + dur) + 8, y + 22, label, size=9.5, fill=color)
        y += 52

    # bracket
    s.path(f"M {tx(0)} 610 L {tx(0)} 626 L {tx(14)} 626 L {tx(14)} 610", stroke=NAVY, sw=1.5)
    s.text((tx(0) + tx(14)) / 2, 650, "полный бюджет ≈ 14.0 с, включая резерв на повторы; жёсткий предел 15 с", size=12, weight=600, fill=NAVY, anchor="middle")

    # bottom panels
    s.rect(40, 690, 650, 240, fill=PANEL, stroke=LINE, rx=14, shadow=True)
    s.text(60, 720, "Правила адаптивности", size=15, weight=700, fill=INK)
    s.lines(60, 746, [
        "1. Mandatory slot каждого диапазона резервируется всегда.",
        "2. 24 ГГц — priority zone внутри K, не пятый диапазон.",
        "3. Retry получает не более 20% бюджета цикла.",
        "4. При угрозе dwell ×5, но очередь не блокируется.",
        "5. Пустой token bucket → перенос повтора на следующий цикл.",
    ], size=10.4, fill=INK, line_height=20)

    s.rect(710, 690, 650, 240, fill=PANEL, stroke=LINE, rx=14, shadow=True)
    s.text(730, 720, "Триггеры повторного сканирования", size=15, weight=700, fill=INK)
    s.lines(730, 746, [
        "• CFAR-аномалия или p_J ≥ τ_J",
        "• рост occupancy / flatness / persistence",
        "• AGC step или подозрение на перегрузку",
        "• GNSS C/N0 ↓ / NIS ↑ / time jump",
        "• потеря LO lock или пропуск плитки",
    ], size=10.4, fill=INK, line_height=20)

    s.rect(1380, 690, 680, 240, fill=PANEL, stroke=LINE, rx=14, shadow=True)
    s.text(1400, 720, "Бюджет цикла (пример)", size=15, weight=700, fill=INK)
    # simple bar
    s.rect(1400, 744, 620, 26, fill="#E2E8F0", stroke="#E2E8F0", rx=6, sw=0)
    cursor = 1400
    for dur, color in [(3.34, TEAL), (0.35, AMBER), (5.0, BLUE), (0.06, "#D97706"), (0.8, PURPLE), (2.14, "#64748B"), (2.31, "#DC2626")]:
        w = 620 * dur / 14.0
        s.rect(cursor, 744, w, 26, fill=color, stroke=color, rx=0, sw=0)
        cursor += w
    s.lines(1400, 792, [
        "Полезное сканирование: 9.55 с (68%)",
        "Настройка/перестройка LO: 2.14 с (15%)",
        "Резерв на повторы: 2.31 с (17%)",
        "Покрытие: 428 плиток за цикл, 100% mandatory",
    ], size=10.4, fill=INK, line_height=20)

    s.rect(40, 950, 2020, 1, fill=LINE, stroke=LINE, rx=0, sw=0)
    s.text(60, 945, "Примечание: тайминг зависит от SDR, downconverter и достижимых sample rates; фактические значения измеряются в preflight и записываются в attestation.", size=9.5, fill=MUTED)

    s.finish(OUT / "scan_cycle.svg")


def decision_ladder():
    W, H = 2000, 1120
    s = SVG(W, H)
    s.rect(0, 0, W, H, fill=BG, stroke=BG, rx=0, sw=0)
    s.text(48, 50, "Лестница доказательств: от аномалии до подтверждения", size=28, weight=700, fill=NAVY)
    s.text(50, 80, "Один и тот же spectral change не должен перескакивать через уровни; подтверждение требует независимых групп evidence", size=12.5, fill=MUTED)

    # two tracks
    s.rect(40, 120, 950, 700, fill=PANEL, stroke=LINE, rx=16, shadow=True)
    s.text(64, 152, "Jamming / interference track", size=16, weight=700, fill=AMBER)
    s.text(64, 174, "энергия + форма спектра + время + независимая проверка", size=10.5, fill=MUTED)

    s.rect(1010, 120, 950, 700, fill=PANEL, stroke=LINE, rx=16, shadow=True)
    s.text(1034, 152, "Spoofing track", size=16, weight=700, fill=PURPLE)
    s.text(1034, 174, "RF-признаки + навигационные измерения; разные пороги", size=10.5, fill=MUTED)

    j_nodes = [
        (80, 210, 360, 60, "S0 · NORMAL", "нет превышения CFAR; baseline в норме", "#F8FAFC", "#CBD5E1", INK),
        (80, 310, 360, 60, "S1 · SPECTRAL_ANOMALY", "CFAR / novelty по одному признаку", "#EFF6FF", "#93C5FD", BLUE),
        (80, 410, 360, 60, "S2 · INTERFERENCE_SUSPECTED", "аномалия + occupancy/bandwidth", "#FFFBEB", "#FCD34D", AMBER),
        (80, 510, 360, 60, "S3 · JAMMING_SUSPECTED", "≥ 2 признака + persistence", "#FFF7ED", "#FB923C", "#C2410C"),
        (80, 610, 360, 60, "S4 · JAMMING_CONFIRMED", "N-of-M + независимая проверка", "#FEF2F2", "#F87171", RED),
    ]
    for x, y, w, h, title, sub, fill, stroke, color in j_nodes:
        s.rect(x, y, w, h, fill=fill, stroke=stroke, rx=11, sw=1.4)
        s.text(x + 18, y + 24, title, size=12.5, weight=700, fill=color)
        s.text(x + 18, y + 44, sub, size=9.8, fill=MUTED)
    for y in (270, 370, 470, 570):
        s.line(260, y, 260, y + 38, marker="arrow")
    # gates
    gates = [
        (280, 270, "CFAR Pfa"),
        (280, 370, "multi-feature"),
        (280, 470, "persistence"),
        (280, 570, "independent check"),
    ]
    for x, y, label in gates:
        s.badge(x, y, label, fill="#F1F5F9", stroke="#CBD5E1", color="#334155", size=9.5, pad_x=8, h=20)
    # side branches: spectral change is not jamming; power-only is not jamming
    s.path("M 440 340 L 560 340 L 560 390", stroke="#94A3B8", sw=1.5, marker="arrow", dash="5 4")
    s.rect(560, 390, 380, 72, fill="#F8FAFC", stroke="#CBD5E1", rx=10, dash="5 4")
    s.text(578, 414, "SPECTRAL_CHANGE", size=12, weight=700, fill="#475569")
    s.lines(578, 432, ["изменение спектра само по себе", "не Spoofing и не Jamming"], size=9.5, fill=MUTED, line_height=13)
    s.path("M 440 440 L 560 440 L 560 500", stroke="#94A3B8", sw=1.5, marker="arrow", dash="5 4")
    s.rect(560, 500, 380, 72, fill="#F8FAFC", stroke="#CBD5E1", rx=10, dash="5 4")
    s.text(578, 524, "ELEVATED_POWER", size=12, weight=700, fill="#475569")
    s.lines(578, 542, ["рост мощности без формы/персистентности", "не Jamming"], size=9.5, fill=MUTED, line_height=13)

    p_nodes = [
        (1050, 210, 360, 60, "P0 · NORMAL", "нет подозрительных признаков", "#F8FAFC", "#CBD5E1", INK),
        (1050, 310, 360, 60, "P1 · SUSPICIOUS_SIGNAL", "novelty / необычная структура", "#F5F3FF", "#C4B5FD", PURPLE),
        (1050, 410, 360, 60, "P2 · SPOOFING_INDICATORS", "RF + несоответствия измерений", "#F5F3FF", "#A78BFA", "#6D28D9"),
        (1050, 510, 360, 60, "P3 · GNSS_SPOOFING_SUSPECTED", "≥ 2 групп + persistence", "#FAF5FF", "#A855F7", "#7E22CE"),
        (1050, 610, 360, 60, "P4 · GNSS_SPOOFING_CONFIRMED", "навигационное подтверждение + N-of-M", "#FDF2F8", "#F472B6", "#BE185D"),
    ]
    for x, y, w, h, title, sub, fill, stroke, color in p_nodes:
        s.rect(x, y, w, h, fill=fill, stroke=stroke, rx=11, sw=1.4)
        s.text(x + 18, y + 24, title, size=12.5, weight=700, fill=color)
        s.text(x + 18, y + 44, sub, size=9.8, fill=MUTED)
    for y in (270, 370, 470, 570):
        s.line(1230, y, 1230, y + 38, marker="arrow-purple")
    p_gates = [
        (1250, 270, "novelty"),
        (1250, 370, "RF + measurements"),
        (1250, 470, "2 evidence groups"),
        (1250, 570, "navigation confirm"),
    ]
    for x, y, label in p_gates:
        s.badge(x, y, label, fill="#F5F3FF", stroke="#DDD6FE", color="#5B21B6", size=9.5, pad_x=8, h=20)

    s.path("M 1410 340 L 1530 340 L 1530 400", stroke="#94A3B8", sw=1.5, marker="arrow", dash="5 4")
    s.rect(1530, 400, 400, 78, fill="#F8FAFC", stroke="#CBD5E1", rx=10, dash="5 4")
    s.text(1548, 424, "RF_SPOOFING_INDICATOR", size=11.5, weight=700, fill="#475569")
    s.lines(1548, 443, ["спектральная аномалия", "не подтверждает spoofing"], size=9.5, fill=MUTED, line_height=13)

    # bottom policy
    s.rect(40, 850, 1920, 220, fill="#0F172A", stroke="#0F172A", rx=16)
    s.text(68, 886, "Политика подтверждения (жёсткие инварианты)", size=15, weight=700, fill="#F8FAFC")
    s.lines(68, 916, [
        "• Jamming CONFIRMED: p_J ≥ τ_J, persistence ≥ ρ_min, ≥ 2 независимых evidence, N-of-M, независимая проверка (gain / antenna / second receiver).",
        "• GNSS Spoofing CONFIRMED: ≥ 2 группы (RF/AGC, position/velocity, time/PPS, C/N0/geometry, multi-constellation) + N последовательных эпох + отсутствие jamming-only объяснения.",
        "• Обычный рост мощности → ELEVATED_POWER. Изменение спектра → SPECTRAL_CHANGE. Одиночный RF-признак → SPOOFING_INDICATORS.",
        "• При недостатке evidence система обязана вернуть SUSPECTED/UNKNOWN, а не CONFIRMED. Ложное подтверждение дороже пропуска.",
    ], size=10.8, fill="#CBD5E1", line_height=24)

    s.finish(OUT / "decision_ladder.svg")


if __name__ == "__main__":
    architecture()
    scan_cycle()
    decision_ladder()
    print("generated:", *(p.name for p in sorted(OUT.glob("*.svg"))), sep="\n  ")
