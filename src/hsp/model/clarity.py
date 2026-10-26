"""Passo C: distribuição do índice de claridade diário kt (README.md#como-o-modelo-funciona, C).

Fontes, conferidas nos artigos originais:

- Bendt, P.; Collares-Pereira, M.; Rabl, A. (1981). The frequency distribution of
  daily insolation values. Solar Energy 27(1), 1-5. Densidade de probabilidade
  P(K) = C·exp(γK) em [Kmin, Kmax] (Eq. 16), C = γ/(exp(γKmax) − exp(γKmin))
  (Eq. 18), média K̄ dada pela Eq. 20 e fração de tempo abaixo de K pela Eq. 22.
  O parâmetro γ é a raiz única da Eq. 20 (o artigo diz que se acha por iteração).
  Kmin = 0,05 (p. 4).
- Hollands, K. G. T.; Huget, R. G. (1983). A probability density function for the
  clearness index, with applications. Solar Energy 30(3), 195-209. Apêndice B,
  Eq. B3: Kmax = 0,6313 + 0,267·K̄ − 11,9·(K̄ − 0,75)⁸, a ser usado com a
  expressão de Bendt et al., com o limite inferior 0,05.

Os artigos validaram K̄ entre 0,3 e 0,7 (Hollands e Huget: fora desse intervalo a
aplicabilidade é desconhecida). O módulo não restringe a faixa; quem chama decide.

Reparametrização (equivalente à Eq. 20, escrita para estabilidade numérica): com
x = (K − Kmin)/(Kmax − Kmin) e g = γ·(Kmax − Kmin), a densidade em x é
∝ exp(g·x) em [0, 1], e a média de x é m(g) = 1/(1 − e^(−g)) − 1/g. A conta das
classes abaixo (limites pela inversão da Eq. 22 e média condicional de cada faixa)
é derivação deste projeto a partir das Eqs. 16 a 22, não consta nos artigos.
"""

import numpy as np
from scipy.optimize import brentq

KT_MIN = 0.05
G_LIMIT = 700.0  # |g| máximo na busca da raiz (evita overflow de exp)
_SERIES_BELOW = 1e-4


class ClarityError(ValueError):
    """K̄T sem solução na distribuição (não se força um valor)."""


def kt_max(kbar: float | np.ndarray) -> float | np.ndarray:
    """Hollands e Huget (1983), Apêndice B, Eq. B3."""
    return 0.6313 + 0.267 * kbar - 11.9 * (kbar - 0.75) ** 8


def mean_unit(g: float) -> float:
    """Média de x sob densidade ∝ exp(g·x) em [0, 1]: m(g) = 1/(1 − e^(−g)) − 1/g."""
    if abs(g) < _SERIES_BELOW:
        return 0.5 + g / 12.0 - g**3 / 720.0
    if g < 0:
        return 1.0 - mean_unit(-g)  # simetria x → 1 − x
    return 1.0 / (-np.expm1(-g)) - 1.0 / g


def solve_g(xbar: float) -> float:
    """Raiz g de m(g) = xbar, com xbar em (0, 1). m é estritamente crescente."""
    if not 0.0 < xbar < 1.0:
        raise ClarityError(f"média normalizada {xbar:.6f} fora de (0, 1)")
    if abs(xbar - 0.5) < 1e-14:
        return 0.0
    try:
        return brentq(lambda g: mean_unit(g) - xbar, -G_LIMIT, G_LIMIT, xtol=1e-14, rtol=1e-14)
    except ValueError as e:
        raise ClarityError(f"sem raiz para a média normalizada {xbar:.6f}") from e


def _quantile_unit(f: np.ndarray, g: float) -> np.ndarray:
    """Inversão da Eq. 22 em x: fração de tempo f → x (g ≥ 0 por simetria)."""
    if abs(g) < _SERIES_BELOW:
        return f.astype(float)
    if g < 0:
        return 1.0 - _quantile_unit(1.0 - f, -g)
    return np.log1p(f * np.expm1(g)) / g


def class_kt(kbar: float, n_classes: int) -> tuple[np.ndarray, float, float]:
    """kt de cada uma das `n_classes` classes equiprováveis, para a média mensal `kbar`.

    Retorna (kt_q, γ, kt_max). Cada kt_q é a média condicional de kt na faixa de
    probabilidade 1/N da classe; sua média simples é `kbar`. Com N = 1 devolve
    exatamente `kbar` (o "dia médio").
    """
    kmax = float(kt_max(kbar))
    if not KT_MIN < kbar < kmax:
        raise ClarityError(f"K̄T = {kbar:.4f} fora de ({KT_MIN}, {kmax:.4f})")
    largura = kmax - KT_MIN
    g = solve_g((kbar - KT_MIN) / largura)
    f = np.linspace(0.0, 1.0, n_classes + 1)
    x = _quantile_unit(f, g)
    a, b = x[:-1], x[1:]
    ell = b - a
    # média condicional numa faixa [a, b]: a + L·m(g·L), pois dentro da faixa a
    # densidade continua exponencial.
    x_medio = a + ell * np.array([mean_unit(g * l) for l in ell])
    kt_q = KT_MIN + largura * x_medio
    gamma = g / largura
    return kt_q, gamma, kmax


def bendt_mean(gamma: float, kmin: float, kmax: float) -> float:
    """Média K̄ pela Eq. 20 de Bendt et al. (1981), na forma literal (para testes)."""
    num = (kmin - 1.0 / gamma) * np.exp(gamma * kmin) - (kmax - 1.0 / gamma) * np.exp(gamma * kmax)
    den = np.exp(gamma * kmin) - np.exp(gamma * kmax)
    return num / den
