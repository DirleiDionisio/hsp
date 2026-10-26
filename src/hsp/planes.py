"""Orientações e inclinações dos planos (README.md#hsp-dimensionar). Definidas só aqui."""

import math

# Azimute na convenção do pvlib: 0 = norte, 90 = leste, 180 = sul, 270 = oeste.
ORIENTATIONS = {
    "norte": 0.0,
    "nordeste": 45.0,
    "leste": 90.0,
    "sudeste": 135.0,
    "sul": 180.0,
    "sudoeste": 225.0,
    "oeste": 270.0,
    "noroeste": 315.0,
}

DEFAULT_TILTS_DEG = (5.0, 10.0, 15.0, 20.0)


def slope_pct_to_deg(pct: float) -> float:
    """Percentual de caimento → graus: atan(pct/100)."""
    return math.degrees(math.atan(pct / 100.0))
