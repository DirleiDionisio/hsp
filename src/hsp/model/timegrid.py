"""Passos A e B: grade temporal, posição solar e extraterrestre (README.md#como-o-modelo-funciona, A–B)."""

from dataclasses import dataclass

import numpy as np
import pandas as pd
from pvlib.irradiance import get_extra_radiation
from pvlib.solarposition import get_solarposition, sun_rise_set_transit_spa

from hsp.atlas import DAYS_IN_MONTH_2010

REFERENCE_YEAR = 2010  # ano de referência, não bissexto (meio do período 1999–2015)
N_DAYS = 365


@dataclass
class TimeGrid:
    """Série temporal de um ponto: `N_DAYS` dias × `n_steps` amostras.

    Cada dia é o dia solar local: 24 h centradas no meio-dia solar verdadeiro
    (trânsito calculado pelo SPA), em passos de `dt_min` minutos, cada amostra no
    meio do seu intervalo. Nada aqui depende do dia UTC.
    """

    lat: float
    lon: float
    dt_min: int
    dt_h: float
    n_steps: int
    zenith: np.ndarray  # (365, S) zênite verdadeiro, graus
    apparent_zenith: np.ndarray  # (365, S) zênite aparente (nível do mar), graus
    azimuth: np.ndarray  # (365, S) azimute solar, graus (0 = norte, 90 = leste)
    cos_z: np.ndarray  # (365, S) cos do zênite verdadeiro
    omega: np.ndarray  # (365, S) ângulo horário, rad (0 no meio-dia solar)
    ws: np.ndarray  # (365,) ângulo horário do pôr do sol geométrico, rad
    doy: np.ndarray  # (365,) dia do ano local solar, 1..365
    e0: np.ndarray  # (365,) irradiância extraterrestre normal, W/m²
    h0_d: np.ndarray  # (365,) total diário extraterrestre horizontal, Wh/m²
    month_of_day: np.ndarray  # (365,) 0..11

    def month_slices(self) -> list[slice]:
        limites = np.concatenate([[0], np.cumsum(DAYS_IN_MONTH_2010)])
        return [slice(int(a), int(b)) for a, b in zip(limites[:-1], limites[1:])]


def _tz_name(lon: float) -> str:
    """Fuso por longitude (meridiano de 15°), só para delimitar o dia local ao SPA."""
    return f"Etc/GMT{int(round(-lon / 15.0)):+d}"


def _declination_from_zenith(phi: float, zenith_deg: np.ndarray, azimuth_deg: np.ndarray,
                             desloc_h: np.ndarray) -> np.ndarray:
    """Declinação (rad) de cada dia a partir do zênite verdadeiro das duas amostras centrais.

    Da geometria, cos θz = sen φ sen δ + cos φ cos δ cos ω, com ω conhecido (15°/h × horas
    desde o trânsito). Com A = sen φ, B = cos φ cos ω e C = cos θz, a equação
    A·sen δ + B·cos δ = C equivale a R·cos(δ − β) = C, com R = √(A² + B²) e
    β = atan2(A, B). Logo δ = β ± acos(C/R). O azimute escolhe a raiz: Sol ao sul do zênite
    (azimute entre 90° e 270°) significa δ < φ, ou seja, δ = β − acos(C/R); ao norte,
    δ = β + acos(C/R). Perto do zênite o azimute é ambíguo, mas aí as duas raízes ficam
    a menos de 2·acos(C/R) uma da outra e o erro é pequeno. O resultado é a média das duas
    amostras vizinhas ao meio-dia.
    """
    centro = zenith_deg.shape[1] // 2
    estimativas = []
    for k in (centro - 1, centro):
        omega = np.radians(15.0 * desloc_h[k])
        a, b = np.sin(phi), np.cos(phi) * np.cos(omega)
        beta = np.arctan2(a, b)
        base = np.arccos(np.clip(np.cos(np.radians(zenith_deg[:, k])) / np.hypot(a, b), -1.0, 1.0))
        ao_sul = (azimuth_deg[:, k] > 90.0) & (azimuth_deg[:, k] < 270.0)
        estimativas.append(np.where(ao_sul, beta - base, beta + base))
    return np.mean(estimativas, axis=0)


def build_time_grid(lat: float, lon: float, dt_min: int = 15) -> TimeGrid:
    """Monta a grade temporal do ponto (`lat`, `lon`) em graus.

    - O trânsito de cada dia vem de `pvlib.solarposition.sun_rise_set_transit_spa`.
    - A posição solar vem de `pvlib.solarposition.get_solarposition` (SPA), com
      pressão e temperatura padrão do pvlib (nível do mar): o zênite aparente
      assim calculado é o que a docstring do `get_relative_airmass` (Kasten e
      Young) e as funções de transposição pedem.
    - `zenith` é o zênite verdadeiro (sem refração), pedido por `erbs`, e é o usado
      no extraterrestre.
    - O ângulo horário de cada amostra é 15°/h × (horas desde o trânsito).
    - O ângulo do pôr do sol geométrico vem da declinação do dia, derivada do zênite
      verdadeiro do SPA nas duas amostras vizinhas ao meio-dia (ver
      `_declination_from_zenith`), de modo que fica consistente com o SPA.
    """
    if 1440 % dt_min:
        raise ValueError("dt_min deve dividir 1440 minutos.")
    n_steps = 1440 // dt_min
    dt_h = dt_min / 60.0

    dias = pd.date_range(f"{REFERENCE_YEAR}-01-01", periods=N_DAYS, freq="D", tz=_tz_name(lon))
    transito = sun_rise_set_transit_spa(dias, lat, lon)["transit"]
    t_transito = transito.dt.tz_convert("UTC").dt.tz_localize(None).to_numpy().astype("datetime64[ns]")

    desloc_h = (np.arange(n_steps) + 0.5 - n_steps / 2.0) * dt_h
    desloc = (desloc_h * 3600e9).astype("timedelta64[ns]")
    tempos = pd.DatetimeIndex((t_transito[:, None] + desloc[None, :]).ravel()).tz_localize("UTC")
    pos = get_solarposition(tempos, lat, lon)
    forma = (N_DAYS, n_steps)
    zenith = pos["zenith"].to_numpy().reshape(forma)
    apparent = pos["apparent_zenith"].to_numpy().reshape(forma)
    azimuth = pos["azimuth"].to_numpy().reshape(forma)

    delta = _declination_from_zenith(np.radians(lat), zenith, azimuth, desloc_h)
    phi = np.radians(lat)
    ws = np.arccos(np.clip(-np.tan(phi) * np.tan(delta), -1.0, 1.0))

    doy = np.arange(1, N_DAYS + 1)
    e0 = np.asarray(get_extra_radiation(doy), dtype=float)
    cos_z = np.cos(np.radians(zenith))
    h0_d = (e0[:, None] * np.clip(cos_z, 0.0, None)).sum(axis=1) * dt_h
    month_of_day = np.repeat(np.arange(12), DAYS_IN_MONTH_2010)
    omega = np.broadcast_to(np.radians(15.0) * desloc_h, forma).copy()
    return TimeGrid(lat, lon, dt_min, dt_h, n_steps, zenith, apparent, azimuth, cos_z, omega,
                    ws, doy, e0, h0_d, month_of_day)
