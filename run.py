#!/usr/bin/env python3
"""Ponto de entrada: python run.py --persona personas/exemplo_games.yaml --dry-run"""

import sys

from motor.cli import main

if __name__ == "__main__":
    sys.exit(main())
