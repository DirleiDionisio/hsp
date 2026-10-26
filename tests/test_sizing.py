"""Cálculo do kWp, perdas, dias, módulos e conversões (README.md#o-que-é-hsp-perdas-e-sombreamento, README.md#hsp-dimensionar)."""

import math

import numpy as np
import pytest

from hsp.planes import slope_pct_to_deg
from hsp.sizing import (DAYS_SIZING, annual_energy, kwp_required, loss_factor, size_modules,
                        total_loss_pct)


def test_dias_somam_365_25_com_fevereiro_28_25():
    assert sum(DAYS_SIZING) == pytest.approx(365.25) and DAYS_SIZING[1] == 28.25


def test_energia_anual_pondera_por_dias():
    assert annual_energy(np.full(12, 5.0)) == pytest.approx(5.0 * 365.25)
    mensal = np.array([6.0] + [4.0] * 11)
    assert annual_energy(mensal) == pytest.approx(6.0 * 31 + 4.0 * (365.25 - 31))
    # não é a média simples do Atlas × 365
    assert annual_energy(mensal) != pytest.approx(mensal.mean() * 365.25, rel=1e-6)


def test_perdas_se_combinam_por_multiplicacao_nunca_por_soma():
    assert loss_factor(25, 10) == pytest.approx(0.675)  # e não 0,65
    assert total_loss_pct(25, 10) == pytest.approx(32.5)
    assert loss_factor(20, 0) == pytest.approx(0.8) and total_loss_pct(0, 0) == 0
    assert total_loss_pct(50, 90) == pytest.approx(95.0)


def test_kwp_necessario_usa_energia_anual():
    e_ano = annual_energy(np.full(12, 5.0))
    kwp = kwp_required(450, e_ano, loss_factor(25, 10))
    assert kwp == pytest.approx(450 * 12 / (5.0 * 365.25 * 0.675))
    # geração anual produzida pelo kWp calculado = geração desejada × 12
    assert kwp * e_ano * loss_factor(25, 10) == pytest.approx(450 * 12)


def test_modulos_arredondamento_e_geracao_estimada():
    e_ano, fator = 1800.0, 0.75
    kwp = 4.05
    m = size_modules(kwp, e_ano, fator, 580)
    assert m.modules == math.ceil(4050 / 580) == 7
    assert m.kwp_installed == pytest.approx(7 * 0.580)
    assert m.generation_month_kwh == pytest.approx(7 * 0.580 * e_ano * fator / 12)


def test_multiplo_exato_de_modulos_nao_vira_mais_um():
    assert size_modules(2.32, 1800, 0.75, 580).modules == 4  # 2320/580 = 4, sem ruído de float
    assert size_modules(0.1 + 0.2 + 2.02, 1800, 0.75, 580).modules == 4  # 2.32 com ruído binário
    assert size_modules(2.3201, 1800, 0.75, 580).modules == 5


def test_conversao_percentual_de_caimento_em_graus():
    assert slope_pct_to_deg(0) == 0
    assert slope_pct_to_deg(100) == pytest.approx(45.0)
    assert slope_pct_to_deg(10) == pytest.approx(math.degrees(math.atan(0.1)))
    assert slope_pct_to_deg(30) == pytest.approx(16.699244, abs=1e-5)
