"""`consultar` e `dimensionar` com o banco real (pulado se não houver banco). Só relações, sem valores do Atlas."""

import json
import time
from pathlib import Path

import pytest

from hsp.cli import main

DB = Path(__file__).resolve().parent.parent / "hsp.db"
pytestmark = pytest.mark.skipif(not DB.exists(), reason=f"banco real {DB} não encontrado")
RIO = ["--lat", "-22.97", "--lon", "-43.18"]


@pytest.fixture(autouse=True)
def _na_pasta_do_banco(monkeypatch):
    monkeypatch.chdir(DB.parent)


def rodar(capsys, *args):
    codigo = main(list(args))
    return codigo, capsys.readouterr()


def test_exemplos_da_spec_rodam_e_ficam_abaixo_de_10_s(capsys):
    for extra in (["--geracao", "450"],
                  ["--geracao", "450", "--perda-percentual", "20", "--sombreamento-percentual", "10", "--potencia-modulo", "580"],
                  ["--geracao", "450", "--inclinacao-percentual", "10", "20", "30", "45"]):
        t0 = time.perf_counter()
        codigo, s = rodar(capsys, "dimensionar", *RIO, *extra)
        assert codigo == 0 and time.perf_counter() - t0 < 10
        assert "Atlas Brasileiro de Energia Solar, INPE" in s.out


def test_modelo_concorda_com_o_atlas_no_plano_da_latitude_no_rio(capsys):
    _, s = rodar(capsys, "dimensionar", *RIO, "--geracao", "450", "--json")
    d = json.loads(s.out)
    assert abs(d["reference"]["model_vs_atlas_pct"]) < 3.0
    assert d["cell"]["distance_km"] < 8.0 and not d["cell"]["used_neighbor"]  # polígono de ~11 km


def test_melhor_plano_no_hemisferio_sul_e_o_norte(capsys):
    _, s = rodar(capsys, "dimensionar", *RIO, "--geracao", "450", "--inclinacao-graus", "5", "10", "15", "20", "25", "--json")
    melhor = next(p for p in json.loads(s.out)["planes"] if p["is_best"])
    assert melhor["orientation"] == "norte"


def _ponto_fora_da_cobertura() -> tuple[str, str]:
    """Centroide de uma posição da grade sem célula, mas com ao menos uma vizinha (descoberta no banco)."""
    from hsp.db import connect, read_metadata
    from hsp.grid import GridMeta, centroid
    con = connect(DB)
    meta = GridMeta.from_metadata(read_metadata(con))
    chaves = {r[0] for r in con.execute("SELECT cell_key FROM cells")}
    con.close()
    for i in range(meta.nx):
        for j in range(meta.ny):
            if i * 1000 + j not in chaves and any(
                    (i + di) * 1000 + j + dj in chaves for di in (-1, 0, 1) for dj in (-1, 0, 1) if (di, dj) != (0, 0)):
                lat, lon = centroid(meta, i, j)
                return str(lat), str(lon)
    raise AssertionError("grade sem posições ausentes")


def test_ponto_fora_da_cobertura_usa_celula_vizinha(capsys):
    lat, lon = _ponto_fora_da_cobertura()
    codigo, s = rodar(capsys, "consultar", "--lat", lat, "--lon", lon, "--inclinacao-graus", "10")
    assert codigo == 0 and "célula vizinha a" in s.out


def test_ilha_oceanica_fora_da_grade(capsys):
    codigo, s = rodar(capsys, "consultar", "--lat", "-3.85", "--lon", "-32.42")
    assert codigo == 1 and "Fernando de Noronha" in s.err


def test_hemisferio_norte_usa_plano_de_referencia_voltado_ao_sul(capsys):
    _, s = rodar(capsys, "consultar", "--lat", "2.82", "--lon", "-60.67", "--inclinacao-graus", "5", "--json")
    d = json.loads(s.out)
    assert d["reference"]["model_azimuth_deg"] == 180.0 and abs(d["reference"]["model_vs_atlas_pct"]) < 2.0
