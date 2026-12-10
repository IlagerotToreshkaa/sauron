"""Контракты данных и перечисления (ядро проекта).

Соответствует доказательной лестнице из docs/01 §1.4, README §Ключевые решения
и политике повторов из docs/03 §3.8. Уровни уверенности:

    Jamming (помехи/РЭБ):
        S1 ELEVATED_POWER      — мощность выше baseline
        S2 SPECTRAL_CHANGE     — изменение спектральной формы
        S3 JAMMING_CONFIRMED   — классифицированная помеха (тип известен)

    Spoofing (подмена):
        P1/P2 SPOOFING_INDICATORS   — одиночный / множественные RF-признаки
        P3   GNSS_SPOOFING_SUSPECTED— сильная совокупность признаков (по RF)
        P4   GNSS_SPOOFING_CONFIRMED— требует нав. измерений + независимой опоры

Важно: по одному IQ-файлу GNSS-спуфинг достигает максимум P3 (SUSPECTED).
P4 требует внешнего GNSS-приёмника и независимого опорного источника
(docs/01 §1.9, docs/03 §3.8).
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any, Optional


class Band(str, Enum):
    KU = "ku"
    K = "k"
    K24 = "k24"
    ISM24 = "ism24"
    GNSS = "gnss"


class Claim(str, Enum):
    """Заявленные утверждения (evidence claims)."""

    CLEAR = "CLEAR"
    ELEVATED_POWER = "ELEVATED_POWER"                # S1
    SPECTRAL_CHANGE = "SPECTRAL_CHANGE"              # S2
    JAMMING_CONFIRMED = "JAMMING_CONFIRMED"          # S3
    SPOOFING_INDICATORS = "SPOOFING_INDICATORS"      # P1/P2
    GNSS_SPOOFING_SUSPECTED = "GNSS_SPOOFING_SUSPECTED"  # P3
    GNSS_SPOOFING_CONFIRMED = "GNSS_SPOOFING_CONFIRMED"  # P4


class JammerType(str, Enum):
    CW = "cw"                    # немодулированный тон / несущая
    NARROWBAND = "narrowband"    # узкополосная помеха
    BROADBAND = "broadband"      # широкополосная шумовая забивка
    SWEPT = "swept"              # качающаяся помеха (chirp)
    PULSED = "pulsed"            # импульсная помеха


class Severity(str, Enum):
    NONE = "none"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass
class IQFrame:
    """Кадр квадратурных отсчётов + метаданные источника (docs/01 §1.4 шаг 5)."""

    samples: Any  # numpy complex128 (не сериализуется в asdict — заменяется None)
    sample_rate_hz: float
    center_freq_hz: Optional[float] = None
    dtype: str = "float32"
    source: str = "file"
    band: str = Band.GNSS.value
    def __post_init__(self):
        if self.samples is not None:
            self.n_samples = int(len(self.samples))
            self.duration_s = self.n_samples / max(self.sample_rate_hz, 1e-9)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["samples"] = None
        return d


@dataclass
class Evidence:
    """Одно свидетельство с provenance (docs/01 §1.2 принцип 7)."""

    claim: str
    band: str = Band.GNSS.value
    confidence: float = 0.0
    details: dict = field(default_factory=dict)
    source: str = "replay"

    def to_dict(self) -> dict:
        return {
            "claim": self.claim,
            "band": self.band,
            "confidence": round(float(self.confidence), 4),
            "details": self.details,
            "source": self.source,
        }


@dataclass
class JammerFinding:
    type: str
    freq_hz: Optional[float] = None
    level_db: Optional[float] = None       # пиковый спектральный уровень над полкой
    level_total_db: Optional[float] = None # интегральная мощность над шумом полосы
    bandwidth_hz: Optional[float] = None
    details: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        d = asdict(self)
        for k in ("freq_hz", "level_db", "level_total_db", "bandwidth_hz"):
            if d[k] is not None:
                d[k] = round(float(d[k]), 3)
        return d


@dataclass
class GnssDetection:
    prn: int
    doppler_hz: float
    cn0_db: float
    code_phase_chips: float
    correlation_peak: float

    def to_dict(self) -> dict:
        return {
            "prn": int(self.prn),
            "doppler_hz": round(float(self.doppler_hz), 2),
            "cn0_db": round(float(self.cn0_db), 2),
            "code_phase_chips": round(float(self.code_phase_chips), 2),
            "correlation_peak": round(float(self.correlation_peak), 3),
        }


@dataclass
class ThreatAssessment:
    """Итоговая оценка угрозы по диапазону (docs/01 §1.4 шаг 10)."""

    band: str = Band.GNSS.value
    verdict: str = "CLEAR"
    severity: str = Severity.NONE.value
    jamming: Optional[dict] = None
    spoofing: Optional[dict] = None
    evidences: list = field(default_factory=list)
    notes: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "band": self.band,
            "verdict": self.verdict,
            "severity": self.severity,
            "jamming": self.jamming,
            "spoofing": self.spoofing,
            "evidences": [e.to_dict() if isinstance(e, Evidence) else e for e in self.evidences],
            "notes": self.notes,
        }


# Человекочитаемые подписи для вердикта.
VERDICT_RU = {
    "CLEAR": "угроз не обнаружено",
    "ELEVATED_POWER": "повышенная мощность (S1)",
    "SPECTRAL_CHANGE": "изменение спектра (S2)",
    "JAMMING": "обнаружена помеха (РЭБ), S3",
    "SPOOFING_INDICATORS": "признаки подмены сигнала (P1/P2)",
    "GNSS_SPOOFING_SUSPECTED": "подозрение на GPS-спуфинг (P3)",
    "GNSS_SPOOFING_CONFIRMED": "GPS-спуфинг подтверждён (P4)",
}

CLAIM_RU = {
    "CLEAR": "чисто",
    "ELEVATED_POWER": "повышенная мощность",
    "SPECTRAL_CHANGE": "изменение спектра",
    "JAMMING_CONFIRMED": "помеха подтверждена",
    "SPOOFING_INDICATORS": "признаки подмены",
    "GNSS_SPOOFING_SUSPECTED": "спуфинг подозревается",
    "GNSS_SPOOFING_CONFIRMED": "спуфинг подтверждён",
}

JAMMER_RU = {
    "cw": "немодулированная несущая (CW)",
    "narrowband": "узкополосная помеха",
    "broadband": "широкополосная шумовая забивка",
    "swept": "качающаяся помеха (swept)",
    "pulsed": "импульсная помеха",
}
