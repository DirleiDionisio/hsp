"""Orquestra o modelo de irradiação no plano para uma célula (README.md#como-o-modelo-funciona, A–H)."""

from dataclasses import dataclass

import numpy as np

from hsp.errors import HspError
from hsp.model.clarity import ClarityError, class_kt
from hsp.model.profile import shape_weights
from hsp.model.separation import MAX_ZENITH, adjusted_diffuse, decompose, fit_monthly_c
from hsp.model.timegrid import TimeGrid, build_time_grid
from hsp.model.transposition import poa_global

CONSERVATION_TOL = 1e-9  # erro relativo máximo de G e DHI' em relação a H_m e D_m


class ModelError(HspError):
    """Falha do modelo numa célula e mês; nunca se força um valor."""


@dataclass(frozen=True)
class ModelConfig:
    n_classes: int = 10
    dt_min: int = 15
    albedo: float = 0.2
    decomposition: str = "erbs"
    transposition: str = "haydavies"  # decisão do usuário (relatório do gate 3); alternativas: perez, isotropic


@dataclass
class CellInputs:
    """Valores do Atlas na célula, em Wh/m²·dia: 12 médias mensais (JAN..DEC) de cada variável."""

    lat: float
    lon: float
    ghi: np.ndarray
    dhi: np.ndarray
    dni: np.ndarray


@dataclass
class CellModel:
    """Passos A–F prontos para uma célula; os passos G–H rodam por plano em `hsp()`."""

    cfg: ModelConfig
    inputs: CellInputs
    grid: TimeGrid
    kbar: np.ndarray  # (12,) K̄T mensal
    gamma: np.ndarray  # (12,) parâmetro γ de Bendt et al., em 1/(índice de claridade)
    kt_max: np.ndarray  # (12,)
    kt_q: np.ndarray  # (12, N) kt de cada classe, antes do reescalonamento
    g: np.ndarray  # (365, N, S) global horizontal, W/m²
    dhi: np.ndarray  # (365, N, S) difusa ajustada DHI', W/m²
    dni: np.ndarray  # (365, N, S) direta normal DNI', W/m²
    c_m: np.ndarray  # (12,) fator de ajuste mensal da difusa
    dni_dev_pct: np.ndarray  # (12,) desvio % de ΣDNI'·Δt em relação ao B_m do Atlas
    conservation_err: float  # maior erro relativo de G e DHI' em relação a H_m e D_m

    def hsp(self, tilt: float, azimuth: float, albedo: float | None = None,
            transposition: str | None = None) -> np.ndarray:
        """HSP mensal (kWh/m²·dia) de um plano. Laje (0°): usa o GHI do Atlas (README.md#como-o-modelo-funciona)."""
        if tilt == 0.0:
            return self.inputs.ghi / 1000.0
        alb = self.cfg.albedo if albedo is None else albedo
        poa = poa_global(tilt, azimuth, self.grid, self.g, self.dhi, self.dni, alb,
                         transposition or self.cfg.transposition)
        diario = poa.sum(axis=-1) * self.grid.dt_h  # (365, N), Wh/m²
        return np.array([diario[sl].mean() for sl in self.grid.month_slices()]) / 1000.0


def _contexto(inp: CellInputs, mes: int) -> str:
    return f"célula lat {inp.lat:.4f}, lon {inp.lon:.4f}, mês {mes + 1}"


def build_cell_model(inp: CellInputs, cfg: ModelConfig = ModelConfig()) -> CellModel:
    """Passos A–F para uma célula. Valida a conservação de G e DHI' (< 1e-9)."""
    grid = build_time_grid(inp.lat, inp.lon, cfg.dt_min)
    sls = grid.month_slices()
    n, s = cfg.n_classes, grid.n_steps
    h0_mes = np.array([grid.h0_d[sl].mean() for sl in sls])
    kbar = inp.ghi / h0_mes

    # C. kt de cada classe e total diário (reescalado para a média mensal exata H_m)
    kt_q = np.empty((12, n))
    gamma = np.empty(12)
    kmax = np.empty(12)
    g_dia = np.empty((grid.h0_d.size, n))
    for m, sl in enumerate(sls):
        try:
            kt_q[m], gamma[m], kmax[m] = class_kt(float(kbar[m]), n)
        except ClarityError as e:
            raise ModelError(f"{_contexto(inp, m)}: {e}") from e
        g_dia[sl] = kt_q[m][None, :] * grid.h0_d[sl][:, None]
        g_dia[sl] *= inp.ghi[m] / g_dia[sl].mean()

    # D. perfil intradiário, normalizado por dia: Σ G_k·Δt = H_dq
    w = shape_weights(grid.omega, grid.ws) * (grid.cos_z > 0.0)
    soma_w = w.sum(axis=1) * grid.dt_h
    g = g_dia[:, :, None] * (w / soma_w[:, None])[:, None, :]

    # E. separação, com ajuste mensal da difusa
    dhi_modelo = decompose(g, grid, cfg.decomposition)
    alto = np.broadcast_to(grid.zenith[:, None, :] > MAX_ZENITH, g.shape)
    c_m = np.empty(12)
    dhi = np.empty_like(g)
    for m, sl in enumerate(sls):
        try:
            c_m[m] = fit_monthly_c(dhi_modelo[sl], g[sl], alto[sl], grid.dt_h, float(inp.dhi[m]))
        except ValueError as e:
            raise ModelError(f"{_contexto(inp, m)}: {e}") from e
        dhi[sl] = adjusted_diffuse(dhi_modelo[sl], g[sl], c_m[m], alto[sl])
    cos_z = np.broadcast_to(grid.cos_z[:, None, :], g.shape)
    dni = np.where(alto | (cos_z <= 0.0), 0.0, (g - dhi) / np.where(cos_z > 0.0, cos_z, 1.0))

    # F. diagnóstico com o DNI do Atlas (não é restrição)
    dni_dia = dni.sum(axis=-1) * grid.dt_h
    dni_mes = np.array([dni_dia[sl].mean() for sl in sls])
    dni_dev = (dni_mes - inp.dni) / inp.dni * 100.0

    # Conservação exata de G e DHI'
    g_mes = np.array([g[sl].sum(axis=-1).mean() * grid.dt_h for sl in sls])
    d_mes = np.array([dhi[sl].sum(axis=-1).mean() * grid.dt_h for sl in sls])
    erro = float(max(np.max(np.abs(g_mes / inp.ghi - 1.0)), np.max(np.abs(d_mes / inp.dhi - 1.0))))
    if erro >= CONSERVATION_TOL:
        raise ModelError(f"conservação de G/DHI' violada (erro relativo {erro:.2e}) na célula "
                         f"lat {inp.lat:.4f}, lon {inp.lon:.4f}")
    return CellModel(cfg, inp, grid, kbar, gamma, kmax, kt_q, g, dhi, dni, c_m, dni_dev, erro)


def annual(monthly: np.ndarray) -> float:
    """Média anual: média simples dos 12 meses (mesma convenção do ANNUAL do Atlas)."""
    return float(np.mean(monthly))
