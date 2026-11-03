#!/usr/bin/env python3
"""
TopGStrategy MT5 Automated Trading Bot - Main Entry Point & Supervisor Runner.
"""
import sys
from pathlib import Path

# Ensure project root is in sys.path
root_dir = Path(__file__).resolve().parent
if str(root_dir) not in sys.path:
    sys.path.insert(0, str(root_dir))

from mt5_trading_bot.watchdog import main

if __name__ == "__main__":
    main()
