"""Irradiação extraterrestre horizontal média mensal (usada no relatório de importação)."""

import numpy as np
from pvlib.irradiance import get_extra_radiation
from pvlib.solarposition import declination_spencer71

from hsp.atlas import DAYS_IN_MONTH_2010


def monthly_mean_h0(lat_deg: np.ndarray) -> np.ndarray:
    """Média mensal do total diário extraterrestre horizontal, em Wh/m²·dia.

    Retorna array (N, 12) para as latitudes `lat_deg` (N,), no ano de referência
    de 365 dias. Para cada dia, integra analiticamente E0·cos(θz) entre o nascer
    e o pôr do sol, com E0 e declinação constantes no dia:

        H0_d = (24/π) · E0 · (cos φ cos δ sen ωs + ωs sen φ sen δ),
        ωs = arccos(−tan φ tan δ)

    E0 vem de `pvlib.irradiance.get_extra_radiation` (Spencer, constante solar
    1366,1 W/m²) e δ de `pvlib.solarposition.declination_spencer71`, ambos de
    Spencer, J. W. (1971), "Fourier series representation of the position of
    the sun", Search 2(5), 172. É um cálculo
    de triagem para o relatório de importação; o modelo do gate 3 integra a série
    de 15 min com o SPA.
    """
    doy = np.arange(1, 366)
    e0 = np.asarray(get_extra_radiation(doy), dtype=float)
    delta = np.asarray(declination_spencer71(doy), dtype=float)
    phi = np.radians(np.asarray(lat_deg, dtype=float))[:, None]

    resultado = np.empty((phi.shape[0], 12))
    inicio = 0
    for mes, dias in enumerate(DAYS_IN_MONTH_2010):
        d = slice(inicio, inicio + dias)
        inicio += dias
        x = -np.tan(phi) * np.tan(delta[d])[None, :]
        ws = np.arccos(np.clip(x, -1.0, 1.0))
        h0 = (24.0 / np.pi) * e0[d][None, :] * (
            np.cos(phi) * np.cos(delta[d])[None, :] * np.sin(ws)
            + ws * np.sin(phi) * np.sin(delta[d])[None, :]
        )
        resultado[:, mes] = h0.mean(axis=1)
    return resultado
