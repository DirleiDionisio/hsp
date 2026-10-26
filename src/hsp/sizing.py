"""Cálculo do kWp necessário (README.md#o-que-é-hsp-perdas-e-sombreamento). Funções puras, sem I/O."""

import math
from dataclasses import dataclass

import numpy as np

# Dias de cada mês no dimensionamento: fevereiro com 28,25 (365,25 dias no ano). Somar mês a mês
# ponderando por dias evita misturar a convenção do Atlas (média simples) com a contagem de dias.
DAYS_SIZING = (31.0, 28.25, 31.0, 30.0, 31.0, 30.0, 31.0, 31.0, 30.0, 31.0, 30.0, 31.0)


def annual_energy(hsp_monthly: np.ndarray) -> float:
    """E_ano = Σ HSP_m × dias_m, em kWh/kWp·ano sem perdas."""
    return float(np.dot(np.asarray(hsp_monthly, dtype=float), DAYS_SIZING))


def loss_factor(losses_pct: float, shading_pct: float) -> float:
    """fator = (1 − perdas/100) × (1 − sombreamento/100): as perdas se combinam por multiplicação."""
    return (1.0 - losses_pct / 100.0) * (1.0 - shading_pct / 100.0)


def total_loss_pct(losses_pct: float, shading_pct: float) -> float:
    """Perda total combinada, em percentual (25% sistema + 10% sombra = 32,5%)."""
    return (1.0 - loss_factor(losses_pct, shading_pct)) * 100.0


def kwp_required(generation_month_kwh: float, e_ano: float, factor: float) -> float:
    """kWp = geração × 12 / (E_ano × fator). Usa a energia anual: os créditos de excedente
    compensam a sazonalidade."""
    return generation_month_kwh * 12.0 / (e_ano * factor)


@dataclass(frozen=True)
class ModuleSizing:
    modules: int
    kwp_installed: float
    generation_month_kwh: float


def size_modules(kwp: float, e_ano: float, factor: float, module_wp: float) -> ModuleSizing:
    """n = ceil(kWp·1000/Wp); kWp instalado = n·Wp/1000; geração = kWp inst. × E_ano × fator / 12.

    O quociente é arredondado a 9 casas antes do teto, para que um múltiplo exato de módulos
    não vire +1 por ruído de ponto flutuante.
    """
    n = math.ceil(round(kwp * 1000.0 / module_wp, 9))
    kwp_inst = n * module_wp / 1000.0
    return ModuleSizing(n, kwp_inst, kwp_inst * e_ano * factor / 12.0)
