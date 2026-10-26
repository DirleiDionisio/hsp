"""Passo D: perfil intradiário da irradiação global (README.md#como-o-modelo-funciona, D).

Fonte, conferida no artigo original: Collares-Pereira, M.; Rabl, A. (1979). The
average distribution of solar radiation: correlations between diffuse and
hemispherical and between daily and hourly insolation values. Solar Energy 22(2),
155-164. Eq. 14:

    r_h(ω, ωs) = (π/T)·(a + b·cos ω)·(cos ω − cos ωs)/(sen ωs − ωs·cos ωs)
    a = 0,409 + 0,5016·sen(ωs − 1,047)
    b = 0,6609 − 0,4767·sen(ωs − 1,047)

com ângulos em rad (1,047 rad = 60°). O ajuste satisfaz a normalização a menos de
1% (artigo, p. 160). Aqui só a forma (a + b·cos ω)·(cos ω − cos ωs) importa: a
normalização é refeita por dia (README.md#como-o-modelo-funciona, D), então a constante e o denominador
da Eq. 14 não entram.
"""

import numpy as np

SIN_OFFSET_RAD = 1.047  # valor do artigo (60°)


def cpr_coefficients(ws: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Coeficientes a e b da Eq. 14 para o ângulo do pôr do sol `ws` (rad)."""
    s = np.sin(ws - SIN_OFFSET_RAD)
    return 0.409 + 0.5016 * s, 0.6609 - 0.4767 * s


def shape_weights(omega: np.ndarray, ws: np.ndarray) -> np.ndarray:
    """Pesos w_k = max(0, (a + b·cos ω_k)·(cos ω_k − cos ωs)).

    `omega` (dias, passos) em rad; `ws` (dias,) em rad.
    """
    a, b = cpr_coefficients(ws)
    cw = np.cos(omega)
    w = (a[:, None] + b[:, None] * cw) * (cw - np.cos(ws)[:, None])
    return np.clip(w, 0.0, None)
