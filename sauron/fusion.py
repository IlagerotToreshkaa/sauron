"""Объединение evidence в итоговую оценку угрозы (docs/01 §1.4 шаг 10).

Собирает свидетельства от детектора помех (S1/S2/S3) и GNSS-детектора (P1/P2/P3)
в единый ThreatAssessment с вердиктом и уровнем критичности.
"""

from __future__ import annotations

from .core import Evidence, Severity, ThreatAssessment, VERDICT_RU


def _jam_severity(findings) -> str:
    types = {f.type for f in findings}
    worst = max((f.level_total_db or f.level_db or 0.0) for f in findings)
    if "broadband" in types or "swept" in types or "pulsed" in types:
        return Severity.HIGH.value
    # cw / narrowband: оценка по интегральной мощности над шумом
    if worst >= 15.0:
        return Severity.HIGH.value
    if worst >= 8.0:
        return Severity.MEDIUM.value
    return Severity.LOW.value


def assess(jam: dict | None, gnss: dict | None, fs: float,
           meta: dict | None = None) -> ThreatAssessment:
    evidences: list[Evidence] = []
    jamming = None
    spoofing = None
    notes: list[str] = []

    # --- помехи / РЭБ ---------------------------------------------------------
    if jam:
        evidences.extend(jam.get("evidences", []))
        findings = jam.get("findings", [])
        claims = [e.claim for e in jam.get("evidences", [])]
        if findings:
            jamming = {
                "detected": True,
                "level": "S3",
                "types": sorted({f.type for f in findings}),
                "findings": [f.to_dict() for f in findings],
            }
        elif "SPECTRAL_CHANGE" in claims:
            jamming = {"detected": False, "level": "S2"}
        elif "ELEVATED_POWER" in claims:
            jamming = {"detected": False, "level": "S1"}

    # --- GNSS спуфинг ---------------------------------------------------------
    if gnss:
        evidences.extend(gnss.get("evidences", []))
        score = gnss.get("spoof_score", 0.0)
        indicators = gnss.get("indicators", [])
        if gnss.get("evidences") and any(
                e.claim == "GNSS_SPOOFING_SUSPECTED" for e in gnss["evidences"]):
            spoofing = {
                "detected": False,
                "level": "P3",
                "score": score,
                "indicators": indicators,
            }
        elif indicators:
            spoofing = {
                "detected": False,
                "level": "P2" if len(indicators) >= 2 else "P1",
                "score": score,
                "indicators": indicators,
            }
        elif gnss.get("metrics", {}).get("indicators_unconfirmed"):
            spoofing = {
                "detected": False,
                "level": "none",
                "score": score,
                "unconfirmed_indicators": gnss["metrics"]["indicators_unconfirmed"],
                "note": "признаки подмены при активной помехе не подтверждены",
            }
            names = ", ".join(i["name"] for i in gnss["metrics"]["indicators_unconfirmed"])
            notes.append(f"при активной помехе признаки подмены не засчитаны без "
                         f"подтверждения ({names}): ложные захваты от помехи")
        elif gnss.get("metrics", {}).get("n_detected", 0) > 0:
            spoofing = {
                "detected": False,
                "level": "none",
                "score": score,
                "note": "GNSS-сигналы приняты, признаков спуфинга нет",
            }

    # --- вердикт и критичность ------------------------------------------------
    verdict = "CLEAR"
    severity = Severity.NONE.value

    jam_sev = _jam_severity(findings) if (jam and jam.get("findings")) else Severity.NONE.value
    spoof_level = spoofing.get("level") if spoofing else "none"

    if jamming and jamming.get("detected"):
        verdict = "JAMMING"
        severity = jam_sev
    elif jamming:
        verdict = {"S2": "SPECTRAL_CHANGE", "S1": "ELEVATED_POWER"}.get(
            jamming.get("level"), "CLEAR")
        severity = Severity.LOW.value

    if spoofing and spoofing.get("level") == "P3":
        if verdict in ("JAMMING", "SPECTRAL_CHANGE", "ELEVATED_POWER"):
            verdict = "JAMMING+GNSS_SPOOFING_SUSPECTED"
        else:
            verdict = "GNSS_SPOOFING_SUSPECTED"
        severity = _max_severity(severity, Severity.HIGH.value)
    elif spoofing and spoofing.get("level") in ("P1", "P2"):
        if verdict == "CLEAR":
            verdict = "SPOOFING_INDICATORS"
            severity = Severity.LOW.value if spoofing["level"] == "P1" else Severity.MEDIUM.value
        else:
            notes.append("одновременно помеха и признаки подмены")
            severity = _max_severity(severity, Severity.MEDIUM.value)

    if (jamming and jamming.get("detected")) and (spoofing and spoofing.get("level") == "P3"):
        severity = Severity.CRITICAL.value

    if spoofing and spoofing.get("level") == "P3":
        notes.append("P4 (CONFIRMED) по одному IQ-файлу недостижим: нужны нав. измерения и независимая опора (docs/01 §1.9).")

    return ThreatAssessment(
        band=meta.get("band", "gnss") if meta else "gnss",
        verdict=verdict,
        severity=severity,
        jamming=jamming,
        spoofing=spoofing,
        evidences=evidences,
        notes=notes,
    )


def _max_severity(a: str, b: str) -> str:
    order = [Severity.NONE.value, Severity.LOW.value, Severity.MEDIUM.value,
             Severity.HIGH.value, Severity.CRITICAL.value]
    return b if order.index(b) > order.index(a) else a
