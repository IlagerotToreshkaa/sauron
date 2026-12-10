#!/usr/bin/env python3
"""Sauron replay-анализатор IQ-файлов — точка входа.

Примеры:
    python analyzer.py list-scenarios
    python analyzer.py synthesize gps_spoof --out gps_spoof.bin
    python analyzer.py analyze gps_spoof.bin --fs 5e6 --gps-prns 1 2 3 4 5 6 7 8
    python analyzer.py selfcheck
    python analyzer.py self-test
"""

from sauron.cli import main

if __name__ == "__main__":
    main()
