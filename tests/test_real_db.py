"""Testes com o banco real. Pulados (com aviso) se o banco não existir."""

import os
import sqlite3
from decimal import Decimal
from pathlib import Path

import pytest

DB = Path(os.environ.get("HSP_DB", "hsp.db"))

pytestmark = pytest.mark.skipif(
    not DB.exists(), reason=f"banco real {DB} não encontrado; rode `hsp importar PASTA` para habilitar"
)


@pytest.fixture(scope="module")
def con():
    c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    yield c
    c.close()


def test_contagens(con):
    assert con.execute("SELECT COUNT(*) FROM cells").fetchone()[0] == 72272
    assert con.execute("SELECT COUNT(*) FROM irradiation").fetchone()[0] == 72272 * 4 * 13
    assert con.execute("SELECT COUNT(*) FROM cells WHERE lat > 0").fetchone()[0] == 5109
    meta = dict(con.execute("SELECT key, value FROM metadata"))
    assert (meta["grid_nx"], meta["grid_ny"]) == ("393", "391")


def test_ida_e_volta_coordenada_indice_exata_em_todas_as_celulas(con):
    meta = dict(con.execute("SELECT key, value FROM metadata"))
    lon0, lat0, passo = (Decimal(meta[k]) for k in ("grid_lon0", "grid_lat0", "grid_step"))
    for key, i, j, lat, lon in con.execute("SELECT cell_key, i, j, lat, lon FROM cells"):
        assert key == i * 1000 + j
        assert Decimal(repr(lon)) == lon0 + i * passo
        assert Decimal(repr(lat)) == lat0 + j * passo


def test_view_kwh(con):
    wh, kwh = con.execute(
        "SELECT i.value_wh, k.value_kwh FROM irradiation i JOIN irradiation_kwh k "
        "USING (cell_key, variable_id, month) LIMIT 1"
    ).fetchone()
    assert kwh == wh / 1000.0


def test_leitura_dos_dados_da_celula_em_menos_de_5_ms(con):
    """Meta de desempenho (README.md#desempenho): lookup por PK em `cells` + faixa de PK em `irradiation`, conexão aberta."""
    import statistics
    import time
    from hsp.db import DbStore, read_cell_values
    store = DbStore(con)
    chaves = [r[0] for r in con.execute("SELECT cell_key FROM cells LIMIT 400")]
    tempos = []
    for k in chaves:
        t0 = time.perf_counter()
        read_cell_values(con, store(*divmod(k, 1000)).cell_key)
        tempos.append((time.perf_counter() - t0) * 1000)
    assert statistics.median(tempos) < 5.0 and max(tempos) < 50.0
