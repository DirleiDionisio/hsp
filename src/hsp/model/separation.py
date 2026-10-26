"""Passo E (e F): separação direta/difusa e ajuste mensal da difusa (README.md#como-o-modelo-funciona, E–F)."""

import numpy as np
from pvlib.irradiance import erbs, erbs_driesse
from scipy.optimize import brentq

MIN_COS_ZENITH = 0.065
MAX_ZENITH = 87.0


def decompose(g: np.ndarray, grid, method: str = "erbs") -> np.ndarray:
    """DHI (W/m²) de cada amostra pela decomposição escolhida; `g` tem forma (dias, N, S).

    Usa `pvlib.irradiance.erbs` (Erbs, Klein e Duffie 1982, Eq. 1) ou
    `erbs_driesse`, com os limites padrão do pvlib (`min_cos_zenith = 0,065`,
    `max_zenith = 87`). As duas docstrings pedem zênite **verdadeiro** (sem
    refração), que é o `grid.zenith`. O dia do ano passado é o do dia solar local.
    Acima de `max_zenith` o pvlib devolve DNI = 0 e DHI = GHI.
    """
    forma = g.shape
    zen = np.broadcast_to(grid.zenith[:, None, :], forma).ravel()
    doy = np.broadcast_to(grid.doy[:, None, None], forma).ravel()
    func = {"erbs": erbs, "erbs_driesse": erbs_driesse}[method]
    dhi = func(g.ravel(), zen, doy, min_cos_zenith=MIN_COS_ZENITH, max_zenith=MAX_ZENITH)["dhi"]
    return np.asarray(dhi).reshape(forma)


def adjusted_diffuse(dhi_model: np.ndarray, g: np.ndarray, c: float, high_zenith: np.ndarray) -> np.ndarray:
    """DHI'_k = min(c·DHI_k, G_k); acima de `max_zenith`, DHI' = G (e DNI' = 0)."""
    return np.where(high_zenith, g, np.minimum(c * dhi_model, g))


def fit_monthly_c(dhi_model: np.ndarray, g: np.ndarray, high_zenith: np.ndarray,
                  dt_h: float, d_target_wh: float) -> float:
    """Acha c tal que a média diária de DHI' (Wh/m²) seja exatamente `d_target_wh`.

    A média é sobre os dias do mês e as classes. Usa `scipy.optimize.brentq`; a função
    é não decrescente em c, vale −D em c = 0 e passa a média de G (> D) na saturação.
    """
    def residuo(c: float) -> float:
        return adjusted_diffuse(dhi_model, g, c, high_zenith).sum(axis=-1).mean() * dt_h - d_target_wh

    hi = 2.0
    while residuo(hi) < 0.0:
        hi *= 2.0
        if hi > 1e8:
            raise ValueError("difusa do Atlas maior que a global do modelo: sem ajuste possível")
    return brentq(residuo, 0.0, hi, xtol=1e-14, rtol=1e-14)
