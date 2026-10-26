"""Testes da amostragem e das métricas da validação (README.md#validação-contra-o-atlas). Dados sintéticos."""

import numpy as np
import pytest

from hsp import validation as v
from hsp.db import AtlasArrays


@pytest.fixture(scope="module")
def atlas_sintetico():
    lats, lons = np.meshgrid(np.arange(-33.7, 5.3, 0.2), np.arange(-73.9, -34.7, 0.2), indexing="ij")
    lat, lon = lats.ravel(), lons.ravel()
    n = lat.size
    return AtlasArrays(np.arange(n), np.arange(n) + 1, np.zeros(n, int), np.zeros(n, int), lat, lon,
                       np.ones((n, 4, 13), dtype=np.int64), {})


def test_amostras_tamanho_disjuncao_e_hemisferio(atlas_sintetico):
    c, t = v.draw_samples(atlas_sintetico)
    assert len(c) == v.N_C and len(t) == v.N_T
    assert len(np.intersect1d(c, t)) == 0
    assert (atlas_sintetico.lat[c] <= 0).all() and (atlas_sintetico.lat[t] <= 0).all()
    assert v.in_rj(atlas_sintetico)[t].sum() >= v.RJ_MIN_CELLS


def test_amostras_deterministicas_pela_semente(atlas_sintetico):
    a1, b1 = v.draw_samples(atlas_sintetico)
    a2, b2 = v.draw_samples(atlas_sintetico)
    assert np.array_equal(a1, a2) and np.array_equal(b1, b2)


def test_amostras_cobrem_todas_as_faixas_de_latitude(atlas_sintetico):
    c, t = v.draw_samples(atlas_sintetico)
    faixas = np.unique(np.floor(atlas_sintetico.lat[atlas_sintetico.lat <= 0] / 4))
    assert set(np.unique(np.floor(atlas_sintetico.lat[t] / 4))) == set(faixas)


def test_garante_celulas_do_rj_trocando_celulas_de_t():
    lats, lons = np.meshgrid(np.arange(-33.7, 0.0, 0.5), np.arange(-73.9, -34.7, 0.5), indexing="ij")
    lat, lon = lats.ravel(), lons.ravel()
    atlas = AtlasArrays(np.arange(lat.size), np.arange(lat.size), np.zeros(lat.size, int), np.zeros(lat.size, int),
                        lat, lon, np.ones((lat.size, 4, 13), dtype=np.int64), {})
    c, t = v.draw_samples(atlas)
    assert v.in_rj(atlas)[t].sum() >= 1 and len(t) == v.N_T


def test_estatisticas_e_criterio():
    e = np.array([[0.01, 0.0], [-0.03, 0.02], [0.02, -0.04]])
    s = v.stats(e[:, 0])
    assert s["viés"] == pytest.approx(0.0) and s["MAE"] == pytest.approx(0.02) and s["máx"] == pytest.approx(0.03)
    assert v.stats(e[:, 0])["P95"] == pytest.approx(np.percentile(np.abs(e[:, 0]), 95))


def test_criterio_aprova_e_reprova():
    n = 100
    ok = np.full((n, 13), 0.01)
    aprovado, _ = v.acceptance(ok, np.full(n, -10.0))
    assert aprovado
    ruim = ok.copy()
    ruim[:, 0] = 0.025  # |viés| anual > 2%
    aprovado, linhas = v.acceptance(ruim, np.full(n, -10.0))
    assert not aprovado and not linhas[0][3]
    faixa_ruim = ok.copy()
    lat = np.full(n, -10.0)
    lat[:10] = -33.0
    faixa_ruim[:10, 0] = 0.04  # faixa de −36° a −32° com viés 4%, anual geral ainda ≤ 2%
    aprovado, linhas = v.acceptance(faixa_ruim, lat)
    assert not aprovado and any("faixa" in l[0] and not l[3] for l in linhas)


def test_erro_relativo_usa_o_anual_do_modelo_como_media_simples():
    class A:
        values = np.full((1, 4, 13), 5000, dtype=np.int64)
        def var(self, code): return self.values[:, 3, :]
    modelo = np.full((1, 12), 5.1)
    e = v.rel_errors(modelo, A(), np.array([0]))
    assert e.shape == (1, 13) and e[0, 0] == pytest.approx(0.02) and e[0, 5] == pytest.approx(0.02)


@pytest.mark.parametrize("conjunto", ["T", "T2"])
def test_conjuntos_de_teste_so_rodam_uma_vez(tmp_path, monkeypatch, conjunto):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "reports").mkdir()
    (tmp_path / "reports" / f"{conjunto}_consumed.json").write_text("{}")
    with pytest.raises(SystemExit, match="já foi consumido"):
        v.run_test(tmp_path / "x.db", conjunto)


def test_t2_e_disjunto_de_c_e_t_sem_alterar_os_sorteios_anteriores(atlas_sintetico):
    c, t = v.draw_samples(atlas_sintetico)
    t2 = v.draw_test2(atlas_sintetico)
    assert len(t2) == v.N_T2
    assert len(np.intersect1d(t2, c)) == 0 and len(np.intersect1d(t2, t)) == 0
    assert (atlas_sintetico.lat[t2] <= 0).all() and v.in_rj(atlas_sintetico)[t2].sum() >= v.RJ_MIN_CELLS
    c2, t_2 = v.draw_samples(atlas_sintetico)
    assert np.array_equal(c, c2) and np.array_equal(t, t_2)
