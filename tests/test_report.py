import numpy as np
import pytest

from hsp.builddb import build_database
from hsp.extraterrestrial import monthly_mean_h0


def _relatorio(dataset, db_path):
    return build_database(dataset.root, db_path, dataset.exp).report


def _por_nome(rel, trecho):
    return [c for c in rel.checks if trecho in c.name]


def test_dados_coerentes_nao_geram_aviso(dataset, db_path):
    rel = _relatorio(dataset, db_path)
    assert rel.n_warnings == 0
    assert any("percentis" in c.name for c in rel.checks)


def test_dhi_maior_que_ghi_gera_aviso(dataset, db_path):
    dataset.rows["DHI"][0][6] = "9000"  # FEB da célula 1
    dataset.write()
    c = _por_nome(_relatorio(dataset, db_path), "DHI ≥ GHI")[0]
    assert c.status == "AVISO" and c.summary.startswith("1 de")
    assert "ID 1" in c.examples[0] and "mês 2" in c.examples[0]


def test_cosseno_zenital_fora_de_0_1_gera_aviso(dataset, db_path):
    dataset.rows["DNI"][0][5] = "1000"  # (GHI - DHI)/DNI > 1
    dataset.write()
    c = _por_nome(_relatorio(dataset, db_path), "Cosseno zenital implícito (")[0]
    assert c.status == "AVISO" and "ID 1" in c.examples[0]


def test_kt_alto_gera_aviso(dataset, db_path):
    dataset.rows["GHI"][0][5] = "12000"
    dataset.write()
    c = _por_nome(_relatorio(dataset, db_path), "K̄T ≥")[0]
    assert c.status == "AVISO" and "K̄T = 1" in c.examples[0]


def test_valor_nao_positivo_gera_aviso(dataset, db_path):
    dataset.rows["LAT_TILT"][2][8] = "0"
    dataset.write()
    c = _por_nome(_relatorio(dataset, db_path), "≤ 0 em LAT_TILT")[0]
    assert c.status == "AVISO" and "ID 3" in c.examples[0]


def test_annual_inconsistente_gera_aviso(dataset, db_path):
    dataset.rows["GHI"][0][4] = "6000"
    dataset.write()
    c = _por_nome(_relatorio(dataset, db_path), "ANNUAL × média simples dos meses em GHI")[0]
    assert c.status == "AVISO" and "ID 1" in c.examples[0]


def test_exemplos_limitados_a_20(dataset, db_path):
    for r in dataset.rows["DHI"]:
        for m in range(5, 17):
            r[m] = "9000"
    dataset.write()
    c = _por_nome(_relatorio(dataset, db_path), "DHI ≥ GHI")[0]
    assert len(c.examples) == 20 and int(c.summary.split()[0]) > 20


def test_h0_mensal_concorda_com_integracao_numerica_do_spa():
    """Confere a integral analítica contra soma de 1 min com posição solar do SPA."""
    import pandas as pd
    from pvlib.irradiance import get_extra_radiation
    from pvlib.solarposition import get_solarposition

    for lat, mes, dias, doy0 in ((-23.0, 1, 31, 1), (-23.0, 6, 30, 152), (3.0, 3, 31, 60)):
        tempos = pd.date_range(f"2010-{mes:02d}-01", periods=dias * 1440 + 2880, freq="1min", tz="UTC")
        # longitude 0: dia solar ≈ dia UTC; as pontas extras são descartadas abaixo
        pos = get_solarposition(tempos, lat, 0.0)
        cosz = np.clip(np.cos(np.radians(pos["zenith"])), 0, None)
        e0 = get_extra_radiation(tempos)
        h = (e0 * cosz / 60.0).groupby(tempos.date).sum()  # Wh/m² por dia
        datas = [d for d in h.index if d.month == mes]
        esperado = float(h.loc[datas].mean())
        obtido = float(monthly_mean_h0(np.array([lat]))[0, mes - 1])
        assert obtido == pytest.approx(esperado, rel=0.005), (lat, mes)
