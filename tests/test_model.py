"""Testes do modelo de irradiação no plano. Entradas sintéticas, nunca do Atlas."""

import numpy as np
import pytest
from pvlib.solarposition import declination_spencer71
from scipy.integrate import quad
from scipy.optimize import brentq

from hsp.model import clarity
from hsp.model.clarity import ClarityError, bendt_mean, class_kt, kt_max, solve_g
from hsp.model.engine import CellInputs, ModelConfig, ModelError, annual, build_cell_model
from hsp.model.profile import cpr_coefficients, shape_weights
from hsp.model.timegrid import build_time_grid
from hsp.model.transposition import poa_global


def sintetico(lat=-23.0, lon=-43.0, kt=0.5, frac_difusa=0.35):
    """Entradas inventadas: GHI = kt·H0 de cada mês, DHI uma fração do GHI, DNI coerente."""
    g = build_time_grid(lat, lon)
    h0 = np.array([g.h0_d[sl].mean() for sl in g.month_slices()])
    ghi = kt * h0
    return CellInputs(lat, lon, ghi, frac_difusa * ghi, (1 - frac_difusa) * ghi / 0.7)


@pytest.fixture(scope="module")
def modelo_sul():
    return build_cell_model(sintetico())


# --- distribuição de claridade (Bendt et al. 1981; Hollands e Huget 1983) ---------------------

def test_kt_max_hollands_huget_eq_b3():
    assert kt_max(0.5) == pytest.approx(0.6313 + 0.267 * 0.5 - 11.9 * 0.25**8)
    assert kt_max(0.75) == pytest.approx(0.6313 + 0.267 * 0.75)


@pytest.mark.parametrize("kbar", [0.3, 0.4, 0.5, 0.6, 0.7, 0.725])
def test_gamma_resolve_a_eq_20_literal_de_bendt(kbar):
    _, gamma, kmax = class_kt(kbar, 10)
    assert bendt_mean(gamma, clarity.KT_MIN, kmax) == pytest.approx(kbar, abs=1e-10)


@pytest.mark.parametrize("kbar", [0.33, 0.5, 0.7])
@pytest.mark.parametrize("n", [1, 5, 10, 20])
def test_classes_media_ordem_e_limites(kbar, n):
    kt, _, kmax = class_kt(kbar, n)
    assert kt.mean() == pytest.approx(kbar, abs=1e-12)
    assert np.all(np.diff(kt) > 0) or n == 1
    assert clarity.KT_MIN < kt.min() and kt.max() < kmax


def test_n_igual_1_e_o_dia_medio():
    assert class_kt(0.55, 1)[0][0] == pytest.approx(0.55, abs=1e-12)


def test_classes_conferem_com_integracao_numerica_das_eqs_16_a_22():
    kbar, n = 0.5, 10
    kt, gamma, kmax = class_kt(kbar, n)
    kmin = clarity.KT_MIN
    c = gamma / (np.exp(gamma * kmax) - np.exp(gamma * kmin))  # Eq. 18

    def f(k):  # Eq. 22
        return (np.exp(gamma * kmin) - np.exp(gamma * k)) / (np.exp(gamma * kmin) - np.exp(gamma * kmax))

    limites = [kmin] + [brentq(lambda k, q=q: f(k) - q / n, kmin, kmax) for q in range(1, n)] + [kmax]
    esperado = [quad(lambda k: k * c * np.exp(gamma * k), a, b)[0] * n for a, b in zip(limites[:-1], limites[1:])]
    assert kt == pytest.approx(esperado, abs=1e-9)


def test_g_pequeno_e_simetria():
    assert solve_g(0.5) == 0.0
    assert solve_g(0.3) == pytest.approx(-solve_g(0.7), rel=1e-10)
    assert clarity.mean_unit(1e-5) == pytest.approx(clarity.mean_unit(2e-4) - 1.9e-4 / 12, rel=1e-6)


@pytest.mark.parametrize("kbar", [0.04, 0.05, 0.95])
def test_k_fora_do_dominio_nao_forca_valor(kbar):
    with pytest.raises(ClarityError):
        class_kt(kbar, 10)


# --- perfil de Collares-Pereira e Rabl (1979) --------------------------------------------------

def test_coeficientes_a_b_eq_14():
    a, b = cpr_coefficients(np.array([np.pi / 2]))
    s = np.sin(np.pi / 2 - 1.047)
    assert a[0] == pytest.approx(0.409 + 0.5016 * s) and b[0] == pytest.approx(0.6609 - 0.4767 * s)


@pytest.mark.parametrize("ws_deg", [70, 80, 90, 100, 110])
def test_perfil_cpr_normaliza_a_menos_de_1_porcento(ws_deg):
    """O artigo afirma normalização a menos de 1% (p. 160); r_h da Eq. 14 com T = 24 h."""
    ws = np.radians(ws_deg)
    om = np.radians(np.arange(-ws_deg + 0.5, ws_deg, 1.0))[None, :]
    a, b = cpr_coefficients(np.array([ws]))
    rh = (np.pi / 24) * (a + b * np.cos(om)) * (np.cos(om) - np.cos(ws)) / (np.sin(ws) - ws * np.cos(ws))
    assert rh.sum() / 15.0 == pytest.approx(1.0, abs=0.01)  # amostras de 1° = 1/15 h


def test_pesos_nao_negativos_e_simetricos():
    om = np.radians(np.arange(-179.5, 180, 1.0))[None, :]
    w = shape_weights(om, np.array([np.radians(95)]))
    assert (w >= 0).all() and w[0] == pytest.approx(w[0][::-1])
    assert w[0][abs(np.degrees(om[0])) > 95].max() == 0


# --- grade temporal ----------------------------------------------------------------------------

def test_grade_temporal_forma_e_simetria():
    g = build_time_grid(-23.0, -43.0)
    assert g.zenith.shape == (365, 96) and g.omega.shape == (365, 96)
    assert g.omega[0, 48] == pytest.approx(np.radians(15 * 7.5 / 60))
    # amostras simétricas em torno do meio-dia solar: zênite quase igual
    assert np.abs(g.zenith[:, 48 + 20] - g.zenith[:, 47 - 20]).max() < 0.7


@pytest.mark.parametrize("lat, lon", [(-23.0, -43.0), (-10.0, -60.0), (4.0, -60.0), (-33.0, -53.0)])
def test_declinacao_derivada_reproduz_o_zenite_do_spa(lat, lon):
    """O ωs vem de δ derivado do zênite do SPA; a geometria tem de voltar ao zênite do SPA."""
    g = build_time_grid(lat, lon)
    phi = np.radians(lat)
    delta = np.arctan(-np.cos(g.ws) / np.tan(phi))
    cosz = np.sin(phi) * np.sin(delta)[:, None] + np.cos(phi) * np.cos(delta)[:, None] * np.cos(g.omega)
    assert np.abs(cosz - g.cos_z)[:, 36:60].max() < 1e-3  # ±3 h do meio-dia


@pytest.mark.parametrize("lat", [-23.0, -33.0, -10.0, 4.0])
def test_ws_e_h0_proximos_da_formula_diaria_de_spencer(lat):
    """Spencer (1971) dá a declinação diária com outra convenção de fase: tolerância de 0,5°."""
    g = build_time_grid(lat, -45.0)
    phi = np.radians(lat)
    delta = declination_spencer71(g.doy)
    ws_ref = np.arccos(np.clip(-np.tan(phi) * np.tan(delta), -1, 1))
    assert np.degrees(np.abs(g.ws - ws_ref)).max() < 0.5
    h0_ref = (24 / np.pi) * g.e0 * (np.cos(phi) * np.cos(delta) * np.sin(ws_ref)
                                   + ws_ref * np.sin(phi) * np.sin(delta))
    assert np.abs(g.h0_d / h0_ref - 1).max() < 0.012  # mensal fica abaixo de 1%


def test_dia_e_solar_local_e_nao_utc():
    """Em lon −70 o meio-dia solar cai ~16:40 UTC; o dia continua o mesmo dia solar."""
    g = build_time_grid(-10.0, -70.0)
    assert (g.cos_z[:, 44:52] > 0).all()  # sol alto em torno do meio da janela, todos os dias


# --- invariantes do modelo (README.md#validação-contra-o-atlas) --------------------------------------------------------

def test_conservacao_de_g_e_dhi(modelo_sul):
    m = modelo_sul
    assert m.conservation_err < 1e-9
    for mes, sl in enumerate(m.grid.month_slices()):
        assert m.g[sl].sum(-1).mean() * m.grid.dt_h == pytest.approx(m.inputs.ghi[mes], rel=1e-9)
        assert m.dhi[sl].sum(-1).mean() * m.grid.dt_h == pytest.approx(m.inputs.dhi[mes], rel=1e-9)


def test_inclinacao_zero_e_o_ghi_do_atlas(modelo_sul):
    assert modelo_sul.hsp(0.0, 0.0) == pytest.approx(modelo_sul.inputs.ghi / 1000.0, rel=1e-12)
    assert modelo_sul.hsp(0.0, 180.0) == pytest.approx(modelo_sul.hsp(0.0, 0.0), rel=1e-12)


def test_perez_inclinacao_zero_contra_ghi_menos_de_0_2_porcento(modelo_sul):
    m = modelo_sul
    poa = poa_global(0.0, 0.0, m.grid, m.g, m.dhi, m.dni, 0.2, "perez")
    mensal = np.array([(poa.sum(-1) * m.grid.dt_h)[sl].mean() for sl in m.grid.month_slices()])
    ref = m.inputs.ghi
    assert np.abs(mensal / ref - 1).max() < 0.002


def test_simetria_leste_oeste_menos_de_0_1_porcento(modelo_sul):
    for tilt in (10.0, 25.0, 45.0):
        l, o = annual(modelo_sul.hsp(tilt, 90.0)), annual(modelo_sul.hsp(tilt, 270.0))
        assert abs(l / o - 1) < 0.001
        ne, no = annual(modelo_sul.hsp(tilt, 45.0)), annual(modelo_sul.hsp(tilt, 315.0))
        assert abs(ne / no - 1) < 0.001


def test_ordem_fisica_abaixo_de_10_graus_sul(modelo_sul):
    n = annual(modelo_sul.hsp(20.0, 0.0))
    l = annual(modelo_sul.hsp(20.0, 90.0))
    o = annual(modelo_sul.hsp(20.0, 270.0))
    s = annual(modelo_sul.hsp(20.0, 180.0))
    assert n > l and n > o and l > s and o > s
    sul = [annual(modelo_sul.hsp(t, 180.0)) for t in (5.0, 10.0, 20.0, 30.0, 45.0)]
    assert all(a > b for a, b in zip(sul, sul[1:]))


def test_deterministico():
    a = build_cell_model(sintetico()).hsp(15.0, 90.0)
    b = build_cell_model(sintetico()).hsp(15.0, 90.0)
    assert np.array_equal(a, b)


def test_classes_convergem_e_n1_muda_o_plano_no_perez():
    """N = 10 e 20 concordam; o dia médio (N = 1) difere no Perez, que é mais não linear."""
    inp = sintetico()
    n10 = build_cell_model(inp, ModelConfig(n_classes=10))
    n20 = build_cell_model(inp, ModelConfig(n_classes=20))
    n1 = build_cell_model(inp, ModelConfig(n_classes=1))
    for tr in ("haydavies", "perez"):
        assert annual(n10.hsp(23.0, 0.0, transposition=tr)) == pytest.approx(
            annual(n20.hsp(23.0, 0.0, transposition=tr)), rel=2e-3)
    assert abs(annual(n1.hsp(23.0, 0.0, transposition="perez"))
               / annual(n10.hsp(23.0, 0.0, transposition="perez")) - 1) > 1e-3


def test_padrao_de_transposicao_e_hay_davies():
    assert ModelConfig().transposition == "haydavies"


def test_hay_davies_inclinacao_zero_proxima_do_ghi(modelo_sul):
    m = modelo_sul
    poa = poa_global(0.0, 0.0, m.grid, m.g, m.dhi, m.dni, 0.2, "haydavies")
    mensal = np.array([(poa.sum(-1) * m.grid.dt_h)[sl].mean() for sl in m.grid.month_slices()])
    assert np.abs(mensal / m.inputs.ghi - 1).max() < 0.002


def test_albedo_aumenta_a_irradiacao_no_plano_inclinado(modelo_sul):
    assert annual(modelo_sul.hsp(30.0, 0.0, albedo=0.4)) > annual(modelo_sul.hsp(30.0, 0.0, albedo=0.1))


# --- falhas explícitas -------------------------------------------------------------------------

def test_difusa_maior_que_global_falha_com_celula_e_mes():
    inp = sintetico()
    inp.dhi = inp.ghi * 1.2
    with pytest.raises(ModelError, match="mês 1"):
        build_cell_model(inp)


def test_k_alto_demais_falha_com_celula_e_mes():
    inp = sintetico(kt=0.95)
    with pytest.raises(ModelError, match="lat -23.0000, lon -43.0000, mês 1"):
        build_cell_model(inp)
