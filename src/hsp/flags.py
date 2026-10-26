"""Validação dos argumentos numéricos da linha de comando (README.md#hsp-dimensionar)."""

import argparse
import math
from pathlib import Path

from hsp.format import fmt
from hsp.planes import DEFAULT_TILTS_DEG, slope_pct_to_deg


def _numero(texto: str) -> float:
    if "," in texto:
        raise argparse.ArgumentTypeError(
            f"'{texto}' usa vírgula; use ponto como separador decimal e espaço entre valores "
            f"(por exemplo, {texto.replace(',', '.')})."
        )
    try:
        v = float(texto)
    except ValueError:
        raise argparse.ArgumentTypeError(f"'{texto}' não é um número.") from None
    if not math.isfinite(v):
        raise argparse.ArgumentTypeError(f"'{texto}' não é um número finito.")
    return v


def _faixa(lo: float | None, hi: float | None, msg: str, estrito_lo: bool = False):
    def conv(texto: str) -> float:
        v = _numero(texto)
        if (lo is not None and (v <= lo if estrito_lo else v < lo)) or (hi is not None and v > hi):
            raise argparse.ArgumentTypeError(f"{fmt(v, 4).rstrip('0').rstrip(',')}: {msg}")
        return v
    return conv


tilt_deg = _faixa(0, 90, "a inclinação deve estar entre 0 e 90 graus.")
slope_pct = _faixa(0, None, "o caimento deve ser maior ou igual a 0 (percentual).")
albedo = _faixa(0, 1, "o albedo deve estar entre 0 e 1 (por exemplo, 0.2).")
losses = _faixa(0, 50, "a perda é um percentual entre 0 e 50 (25 significa 25%, não 0,25).")
shading_loss = _faixa(0, 90, "a perda por sombreamento é um percentual entre 0 e 90 (10 significa 10%).")
module_wp = _faixa(50, 1000, "a potência do módulo deve estar entre 50 e 1000 Wp (informe em W, não em kW).")
generation = _faixa(0, None, "a geração mensal deve ser maior que 0 (kWh/mês).", estrito_lo=True)


def caminho_banco() -> Path:
    """O banco é sempre `hsp.db`, na pasta atual."""
    return Path("hsp.db").resolve()


def tilt_specs(tilts: list[float] | None, slopes: list[float] | None) -> list[tuple[float, float | None]]:
    """Lista de (inclinação em graus, caimento % informado ou None), na ordem dada e sem repetição."""
    if slopes is not None:
        itens = [(slope_pct_to_deg(p), p) for p in slopes]
    else:
        itens = [(t, None) for t in (tilts if tilts is not None else DEFAULT_TILTS_DEG)]
    vistos, saida = set(), []
    for item in itens:
        if item[0] not in vistos:
            vistos.add(item[0])
            saida.append(item)
    return saida
