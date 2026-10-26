"""Acesso de leitura ao banco SQLite gerado por `hsp importar`."""

import sqlite3
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from hsp.atlas import VARIABLES
from hsp.errors import HspError


@dataclass
class AtlasArrays:
    """Todas as células e valores, ordenados por cell_key. `values` é (N, 4, 13) em Wh/m²·dia.

    Eixo 1: GHI, DHI, DNI, LAT_TILT. Eixo 2: 0 = anual, 1 a 12 = janeiro a dezembro.
    """

    cell_key: np.ndarray
    atlas_id: np.ndarray
    i: np.ndarray
    j: np.ndarray
    lat: np.ndarray
    lon: np.ndarray
    values: np.ndarray
    metadata: dict[str, str]

    def var(self, code: str) -> np.ndarray:
        """(N, 13) da variável `code`."""
        return self.values[:, [v.code for v in VARIABLES].index(code), :]


def connect(path: Path) -> sqlite3.Connection:
    if not Path(path).exists():
        raise HspError(f"Banco não encontrado em {path}. Rode `hsp importar PASTA` primeiro.")
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def load_all(path: Path) -> AtlasArrays:
    con = connect(path)
    try:
        cells = np.array(con.execute(
            "SELECT cell_key, atlas_id, i, j, lat, lon FROM cells ORDER BY cell_key").fetchall())
        n = len(cells)
        cur = con.execute("SELECT value_wh FROM irradiation ORDER BY cell_key, variable_id, month")
        valores = np.fromiter((r[0] for r in cur), dtype=np.int64, count=n * 4 * 13).reshape(n, 4, 13)
        meta = dict(con.execute("SELECT key, value FROM metadata"))
    finally:
        con.close()
    return AtlasArrays(cells[:, 0].astype(np.int64), cells[:, 1].astype(np.int64),
                       cells[:, 2].astype(np.int64), cells[:, 3].astype(np.int64),
                       cells[:, 4], cells[:, 5], valores, meta)


def read_metadata(con: sqlite3.Connection) -> dict[str, str]:
    return dict(con.execute("SELECT key, value FROM metadata"))


class DbStore:
    """Busca uma célula por (i, j) por chave primária: cell_key = i·1000 + j."""

    def __init__(self, con: sqlite3.Connection) -> None:
        self._con = con

    def __call__(self, i: int, j: int):
        from hsp.grid import CellRef
        row = self._con.execute(
            "SELECT cell_key, atlas_id, i, j, lat, lon FROM cells WHERE cell_key = ?", (i * 1000 + j,)
        ).fetchone()
        return CellRef(*row) if row else None


def read_cell_values(con: sqlite3.Connection, cell_key: int) -> np.ndarray:
    """(4, 13) em Wh/m²·dia da célula: GHI, DHI, DNI, LAT_TILT × (anual, jan..dez).

    Leitura por faixa da chave primária (cell_key, variable_id, month).
    """
    rows = con.execute(
        "SELECT variable_id, month, value_wh FROM irradiation WHERE cell_key = ? "
        "ORDER BY variable_id, month", (cell_key,)).fetchall()
    if len(rows) != 4 * 13:
        raise HspError(f"Banco inconsistente: célula {cell_key} tem {len(rows)} valores (esperado 52). "
                       "Rode `hsp importar PASTA --forcar`.")
    return np.array([r[2] for r in rows], dtype=np.int64).reshape(4, 13)
