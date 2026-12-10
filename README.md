# Sauron — Multi-Band RF Threat Detection System

**Статус:** фаза 1 — архитектура и план MVP. Код продуктовых модулей намеренно ещё не создан: по требованию сначала фиксируются архитектура, математические модели, интерфейсы и критерии приёмки.

Система — **пассивная**: только приём и анализ радиочастотной обстановки. В ней нет генерации помех, передачи поддельных сигналов или управления передатчиками. Абстракция SDR не содержит TX-методов; это проверяется статически и на старте.

## Документы фазы 1

| # | Документ | Содержание |
|---|---|---|
| 1 | [Архитектура системы](docs/01_system_architecture.md) | блок-схема, слои, поток 14 шагов, частотный план, 24 ГГц как priority zone |
| 2 | [Аппаратная архитектура](docs/02_hardware_architecture.md) | тракты Ku/K/2.4/GNSS, downconverter, таблица оборудования, совместимость, расчёты |
| 3 | [Алгоритм сканирования](docs/03_scan_algorithm.md) | state machine, планировщик, бюджет цикла, adaptive retry без остановки |
| 4 | [Математические модели](docs/04_detection_models.md) | PSD/CFAR, Jamming, RF Spoofing Indicators, GNSS Spoofing, fusion, метрики |
| 5 | [Структура ПО](docs/05_software_structure.md) | пакеты, интерфейсы, конфигурация, SQLite, потоки, Simulation Mode, тесты |
| 6 | [План MVP](docs/06_mvp_plan.md) | этапы, критерии приёмки, матрица сценариев, риски, порядок модулей |

## Диаграммы

- [Блок-схема системы](docs/diagrams/system_architecture.png) · [SVG](docs/diagrams/system_architecture.svg)
- [Бюджет последовательного цикла](docs/diagrams/scan_cycle.png) · [SVG](docs/diagrams/scan_cycle.svg)
- [Лестница доказательств](docs/diagrams/decision_ladder.png) · [SVG](docs/diagrams/decision_ladder.svg)

![Архитектура](docs/diagrams/system_architecture.png)

## Ключевые решения

1. **Четыре направления, а не пять.** 24 ГГц — `priority_zone` внутри K-band (18–27 ГГц), с отдельным профилем, порогами и журналом, но без создания непересекающегося «пятого диапазона».
2. **Заявленная частота ≠ подтверждённое покрытие.** Каждая плитка получает `CoverageAttestation` только после readback, проверки LO lock, шума, зеркального канала, NF и sample rate. Состояние `TUNED_UNVERIFIED` не допускается в план сканирования как «покрытие».
3. **Разные пороги для разных диапазонов.** У Ku, K, 24 ГГц, 2.4 ГГц и GNSS — собственные baseline, Pfa, признаки, ML-модели и журналы.
4. **Подтверждение — отдельный уровень.** Рост мощности → `ELEVATED_POWER`; изменение спектра → `SPECTRAL_CHANGE`; одиночный RF-признак → `SPOOFING_INDICATORS`; `JAMMING_CONFIRMED` и `GNSS_SPOOFING_CONFIRMED` требуют независимых групп evidence и persistence.
5. **Сканирование не останавливается.** Повторное сканирование ограничено token bucket (≤20% бюджета цикла); mandatory-слоты диапазонов резервируются всегда.
6. **Simulation Mode — first-class.** Те же интерфейсы `SDRDevice`/`GNSSReceiver`, синтетический IQ, scenario player, ground truth; CI и демонстрация без hardware.

## Replay-анализатор IQ (реализовано)

Пакет `sauron/` + `analyzer.py` — replay-анализатор IQ-файлов (docs/01 §1.8, режим
`replay`): детекция помех (РЭБ) S1/S2/S3 и GPS L1 C/A спуфинга P1/P2/P3 с
fusion-вердиктом и отчётами. DSP-ядро — чистый NumPy + Pillow (без SciPy/Matplotlib),
что соответствует ADR-007. Модели описаны в
[docs/04_detection_models.md](docs/04_detection_models.md).

### Запуск

```bash
python analyzer.py list-scenarios
python analyzer.py synthesize gps_spoof --out gps_spoof.bin
python analyzer.py analyze gps_spoof.bin --gps-prns 1 2 3 4 5 6 7 8
python analyzer.py selfcheck      # проверка генератора C/A-кода
python analyzer.py self-test      # 9 сценариев против ground truth
```

`analyze` по умолчанию ищет все 32 PRN; для скорости укажите `--gps-prns 1..8`.
При `synthesize` рядом с IQ пишется sidecar JSON (`fs`, dtype, ground truth) —
`analyze` подхватывает его автоматически, поэтому `--fs`/`--dtype` можно не задавать.

### Форматы IQ

Сырой бинарник (`int8/16/32/float`, interleaved/planar, little/big endian), `.npy`,
`.wav`, SigMF (`.sigmf-meta`). Сравнение с чистым baseline: `--baseline clean.bin`.

### Структура пакета

| Модуль | Ответственность |
|---|---|
| `sauron/core.py` | контракты данных, claims, тиры S/P |
| `sauron/iq_io.py` | загрузка IQ |
| `sauron/dsp.py` | Welch PSD, спектрограмма, статистики, пики |
| `sauron/jamming.py` | детектор помех S1/S2/S3 |
| `sauron/gnss.py` | C/A-код, аквизиция, C/N0, спуфинг P1–P3 |
| `sauron/fusion.py` | вердикт по доказательной лестнице |
| `sauron/synthesize.py` | синтетические сценарии + ground truth |
| `sauron/report.py`, `plot.py` | JSON / текст / графики (Pillow) |
| `sauron/cli.py` | интерфейс командной строки |

## Следующий шаг

Адаптеры живых источников (SoapySDR/UHD) и потоковый back-end (GNU Radio) для
режимов `simulation`/`hardware`, затем `docs/05_software_structure.md` и
`docs/06_mvp_plan.md` (структура ПО и критерии приёмки MVP).
