"""Passo G: transposição para o plano inclinado (README.md#como-o-modelo-funciona, G)."""

import numpy as np
from pvlib.atmosphere import get_relative_airmass
from pvlib.irradiance import get_total_irradiance

PEREZ_COEFFS = "allsitescomposite1990"  # só usado quando model="perez"


def poa_global(tilt: float, azimuth: float, grid, g: np.ndarray, dhi: np.ndarray, dni: np.ndarray,
               albedo: float, model: str = "haydavies") -> np.ndarray:
    """Irradiância no plano (W/m²), forma (dias, N, S), só nas amostras com Sol acima do horizonte.

    - `get_total_irradiance` com o modelo pedido. O padrão do projeto é Hay-Davies (Hay, J. E.;
      Davies, J. A., 1980, Calculations of the solar radiation incident on an inclined surface,
      Proc. First Canadian Solar Radiation Data Workshop, p. 59, via pvlib `haydavies`; ver
      também Loutzenhiser et al., 2007, Solar Energy 81, 254-267). Escolhido pelo usuário
      em 2026-10-25 por ficar mais perto do Atlas que o Perez (Perez, R. et al., 1990, Solar
      Energy 44(5), 271-289, coeficientes `allsitescomposite1990`), que segue disponível.
      O isotrópico (Liu e Jordan) também. As equações vêm do pvlib 0.16.1; este módulo
      só escolhe os insumos.
    - Zênite **aparente** (as docstrings de `perez` e `haydavies` pedem aparente) e
      azimute solar do SPA; o ângulo de incidência usa os mesmos.
    - `dni_extra` por dia (Spencer, o mesmo do restante do modelo).
    - Massa de ar relativa (não corrigida por pressão) de `get_relative_airmass`, modelo
      padrão `kastenyoung1989`, que pede zênite aparente.
    - Albedo sempre explícito (o padrão do pvlib é 0,25).
    As amostras com Sol abaixo do horizonte (G = 0) valem 0.
    """
    forma = g.shape
    ativo = np.broadcast_to(grid.cos_z[:, None, :] > 0.0, forma) & (g > 0.0)
    resultado = np.zeros(forma)
    if not ativo.any():
        return resultado

    def pegar(a: np.ndarray) -> np.ndarray:
        return np.broadcast_to(a, forma)[ativo]

    zen_ap = pegar(grid.apparent_zenith[:, None, :])
    poa = get_total_irradiance(
        tilt, azimuth, zen_ap, pegar(grid.azimuth[:, None, :]),
        dni[ativo], g[ativo], dhi[ativo],
        dni_extra=pegar(grid.e0[:, None, None]),
        airmass=get_relative_airmass(zen_ap),
        albedo=albedo, model=model, model_perez=PEREZ_COEFFS,
    )["poa_global"]
    resultado[ativo] = np.nan_to_num(np.asarray(poa), nan=0.0)
    return resultado
