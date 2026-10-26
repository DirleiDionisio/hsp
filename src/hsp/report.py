"""Relatório de importação (docs/banco-e-grade.md#relatório-de-importação): anomalias físicas viram avisos, não abortam."""

from dataclasses import dataclass, field

import numpy as np

from hsp.atlas import VARIABLES
from hsp.extraterrestrial import monthly_mean_h0
from hsp.format import fmt, fmt_int

MAX_EXAMPLES = 20
KT_WARN = 0.85
ANNUAL_TOL_WH = 1.5
PERCENTILES = (0, 1, 5, 25, 50, 75, 95, 99, 100)


@dataclass
class Check:
    name: str
    status: str  # "OK", "AVISO" ou "INFO"
    summary: str
    examples: list[str] = field(default_factory=list)


@dataclass
class ImportReport:
    checks: list[Check]

    @property
    def n_warnings(self) -> int:
        return sum(1 for c in self.checks if c.status == "AVISO")

    def render(self) -> str:
        linhas = ["Relatório de importação", "=" * 23]
        for c in self.checks:
            linhas.append(f"[{c.status}] {c.name}: {c.summary}")
            if c.examples:
                linhas.append(f"      Exemplos (até {MAX_EXAMPLES}):")
                linhas.extend(f"        {e}" for e in c.examples)
        linhas.append("")
        linhas.append(
            f"{self.n_warnings} aviso(s). Avisos indicam anomalias físicas nos dados "
            "do Atlas; nenhuma linha foi descartada."
        )
        return "\n".join(linhas)


def _mes(m: int) -> str:
    return "anual" if m == 0 else f"mês {m}"


def _celula(cells, k: int) -> str:
    return (
        f"ID {int(cells.atlas_id[k])} (lat {fmt(cells.lat[k], 4)}; "
        f"lon {fmt(cells.lon[k], 4)})"
    )


def _check_mask(name, mask, cells, total, month_offset, extra=None, ok_text="nenhuma ocorrência"):
    """Monta um Check a partir de uma máscara (N, M) de violações."""
    n = int(mask.sum())
    if n == 0:
        return Check(name, "OK", f"{ok_text} em {fmt_int(total)} valores.")
    exemplos = []
    for k, m in np.argwhere(mask)[:MAX_EXAMPLES]:
        texto = f"{_celula(cells, int(k))}, {_mes(int(m) + month_offset)}"
        if extra is not None:
            texto += f": {extra(int(k), int(m))}"
        exemplos.append(texto)
    return Check(name, "AVISO", f"{fmt_int(n)} de {fmt_int(total)} valores.", exemplos)


def build_report(cells, values: dict[str, np.ndarray], tables) -> ImportReport:
    """Executa as verificações do relatório de importação (docs/banco-e-grade.md) sobre os dados já validados e alinhados."""
    n = len(cells.atlas_id)
    ghi, dhi = values["GHI"], values["DHI"]
    dni, tilt = values["DNI"], values["LAT_TILT"]
    checks: list[Check] = []

    n_rows = tables[0].n_rows
    checks.append(Check(
        "Linhas e consistência ID ↔ coordenada", "OK",
        f"{fmt_int(n_rows)} linhas em cada um dos 4 arquivos; cada ID tem as mesmas "
        "LON/LAT nos 4 arquivos; sem IDs duplicados; valores todos numéricos e inteiros.",
    ))
    checks.append(Check(
        "Grade", "INFO",
        f"{fmt_int(n)} células em grade regular de {fmt(float(cells.step), 1)}° "
        f"({cells.nx} × {cells.ny} posições); origem lon {fmt(float(cells.lon0), 4)}, "
        f"lat {fmt(float(cells.lat0), 4)}; "
        f"{fmt_int(int((cells.lat > 0).sum()))} células com latitude > 0.",
    ))

    for var in VARIABLES:
        v = values[var.code]
        checks.append(_check_mask(
            f"Valores ≤ 0 em {var.code}", v <= 0, cells, v.size, 0,
            extra=lambda k, m, v=v: f"{fmt_int(int(v[k, m]))} Wh/m²·dia",
        ))

    h0 = monthly_mean_h0(cells.lat)
    kt = ghi[:, 1:] / h0
    checks.append(_check_mask(
        f"Índice de claridade mensal K̄T ≥ {fmt(KT_WARN)}", kt >= KT_WARN, cells, kt.size, 1,
        extra=lambda k, m: f"K̄T = {fmt(kt[k, m], 3)}",
    ))
    checks.append(Check(
        "K̄T mensal (GHI / H0 média do mês)", "INFO",
        f"mínimo {fmt(float(kt.min()), 3)}, mediana {fmt(float(np.median(kt)), 3)}, "
        f"máximo {fmt(float(kt.max()), 3)}.",
    ))

    checks.append(_check_mask(
        "DHI ≥ GHI (esperado DHI < GHI)", dhi[:, 1:] >= ghi[:, 1:], cells, dhi[:, 1:].size, 1,
        extra=lambda k, m: f"DHI {fmt_int(int(dhi[k, m + 1]))}, GHI {fmt_int(int(ghi[k, m + 1]))}",
    ))

    with np.errstate(divide="ignore", invalid="ignore"):
        cosz = (ghi[:, 1:] - dhi[:, 1:]) / dni[:, 1:]
    ruim = ~((dni[:, 1:] > 0) & (cosz > 0) & (cosz < 1))
    c = _check_mask(
        "Cosseno zenital implícito (GHI − DHI)/DNI fora de (0, 1)", ruim, cells, cosz.size, 1,
        extra=lambda k, m: (
            f"(GHI − DHI)/DNI = {fmt(cosz[k, m], 3)}" if dni[k, m + 1] > 0 else "DNI ≤ 0"
        ),
    )
    checks.append(c)
    bom = ~ruim
    if bom.any():
        checks.append(Check(
            "Cosseno zenital implícito", "INFO",
            f"mínimo {fmt(float(cosz[bom].min()), 3)}, mediana {fmt(float(np.median(cosz[bom])), 3)}, "
            f"máximo {fmt(float(cosz[bom].max()), 3)}.",
        ))

    for var in VARIABLES:
        v = values[var.code].astype(float)
        dif = np.abs(v[:, 0] - v[:, 1:].mean(axis=1))
        n_ruim = int((dif > ANNUAL_TOL_WH).sum())
        resumo = f"diferença máxima {fmt(float(dif.max()), 2)} Wh (limite {fmt(ANNUAL_TOL_WH, 1)} Wh)."
        if n_ruim == 0:
            checks.append(Check(f"ANNUAL × média simples dos meses em {var.code}", "OK", resumo))
        else:
            exemplos = [
                f"{_celula(cells, int(k))}: diferença {fmt(float(dif[k]), 2)} Wh"
                for k in np.flatnonzero(dif > ANNUAL_TOL_WH)[:MAX_EXAMPLES]
            ]
            checks.append(Check(
                f"ANNUAL × média simples dos meses em {var.code}", "AVISO",
                f"{fmt_int(n_ruim)} células acima do limite; {resumo}", exemplos,
            ))

    razao = tilt[:, 0] / ghi[:, 0]
    pct = np.percentile(razao, PERCENTILES)
    checks.append(Check(
        "Razão Latitude Tilted / GHI anual (percentis)", "INFO",
        "; ".join(f"P{p} = {fmt(float(x), 3)}" for p, x in zip(PERCENTILES, pct)) + ".",
    ))
    return ImportReport(checks)
