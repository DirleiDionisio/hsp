"""Cores ANSI para o terminal. Só pinta quando a saída é um terminal; `NO_COLOR` desliga, `FORCE_COLOR` liga."""

import os
import sys

_CODES = {"bold": "1", "dim": "2", "red": "31", "green": "32", "yellow": "33", "cyan": "36"}


def color_enabled() -> bool:
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR", "0") not in ("", "0"):
        return True
    return sys.stdout.isatty() and os.environ.get("TERM") != "dumb"


def paint(text: str, *styles: str) -> str:
    if not styles or not color_enabled():
        return text
    return f"\033[{';'.join(_CODES[s] for s in styles)}m{text}\033[0m"
