"""Saída de `consultar` e `dimensionar`: texto no terminal (pt-BR) e JSON (números nativos)."""

import math
from dataclasses import dataclass

import numpy as np

from hsp.analysis import CellAnalysis, PlaneResult
from hsp.atlas import VARIABLES
from hsp.citation import CITATION_INPE, CITATION_LABREN, citation_text
from hsp.format import fmt, fmt_compact, fmt_pct
from hsp.sizing import ModuleSizing, annual_energy, kwp_required, loss_factor, size_modules, total_loss_pct
from hsp.style import paint

MESES = "jan fev mar abr mai jun jul ago set out nov dez".split()
VARIAVEIS_ROTULO = {"GHI": "GHI (horizontal)", "DHI": "DHI (difusa)", "DNI": "DNI (direta normal)",
                    "LAT_TILT": "Latitude Tilted"}

FOOTER_PERDAS = ("O kWp já considera as perdas informadas. A perda por sombreamento representa irradiação "
                 "bloqueada: com inversor string, sombra parcial pode causar perda elétrica bem maior que a "
                 "proporcional; com microinversores ou otimizadores, a perda tende a ser próxima da proporcional.")
FOOTER_EW = ("Leste e oeste, nordeste e noroeste, sudeste e sudoeste têm o mesmo resultado por construção do "
             "modelo (médias diárias não informam a diferença entre manhã e tarde).")
# Pares espelhados em torno do meridiano: o modelo dá o mesmo resultado para os dois lados.
PARES_ESPELHADOS = {"leste": "oeste", "nordeste": "noroeste", "sudeste": "sudoeste"}


def table(headers: list[str], rows: list[list[str]], left_cols: tuple[int, ...] = (0,), pintar=None) -> str:
    """Tabela alinhada em colunas. `pintar(i, j, texto)` pinta a célula já alinhada (i = -1 no cabeçalho)."""
    larguras = [max(len(c) for c in col) for col in zip(headers, *rows)]
    def linha(cels, i):
        alinhadas = [c.ljust(w) if k in left_cols else c.rjust(w) for k, (c, w) in enumerate(zip(cels, larguras))]
        return "  ".join(pintar(i, k, c) for k, c in enumerate(alinhadas)) if pintar else "  ".join(alinhadas)
    return "\n".join([linha(headers, -1), "  ".join("-" * w for w in larguras), *(linha(r, i) for i, r in enumerate(rows))])


def cabecalho_ciano(i: int, j: int, texto: str) -> str:
    """`pintar` de `table`: só o cabeçalho (i = -1) em ciano e negrito."""
    return paint(texto, "bold", "cyan") if i < 0 else texto


def fmt_tilt(plane: PlaneResult) -> str:
    deg = fmt(plane.tilt_deg, 0 if float(plane.tilt_deg).is_integer() else 1)
    if plane.slope_pct is not None:
        return f"{fmt(plane.slope_pct, 0 if float(plane.slope_pct).is_integer() else 1)}% ({fmt(plane.tilt_deg, 1)}°)"
    return f"{deg}°"


def fmt_tilt_ambos(plane: PlaneResult) -> str:
    """Inclinação em graus e em percentual de caimento; o que o usuário informou vem primeiro."""
    if plane.slope_pct is not None:
        return fmt_tilt(plane)
    if plane.tilt_deg >= 90:
        return "90° (vertical)"
    pct = round(math.tan(math.radians(plane.tilt_deg)) * 100.0, 1)
    return f"{fmt(plane.tilt_deg, 0 if float(plane.tilt_deg).is_integer() else 1)}° ({fmt(pct, 0 if pct.is_integer() else 1)}%)"


def orient_name(orientation: str) -> str:
    """Os pares espelhados saem juntos nas tabelas de texto (ex.: "Leste/Oeste")."""
    if orientation in PARES_ESPELHADOS:
        return f"{orientation.capitalize()}/{PARES_ESPELHADOS[orientation].capitalize()}"
    return orientation.capitalize()


def sem_espelhos(planos: list[PlaneResult]) -> list[PlaneResult]:
    """Planos para exibir: oeste, noroeste e sudoeste ficam de fora, representados por leste, nordeste e sudeste."""
    return [p for p in planos if p.orientation not in PARES_ESPELHADOS.values()]


def plane_label(p: PlaneResult) -> str:
    return f"Laje {fmt_tilt(p)}" if p.orientation is None and p.tilt_deg == 0 else f"{orient_name(p.orientation)} {fmt_tilt(p)}"


def _lista(a: np.ndarray) -> list[float]:
    return [float(x) for x in a]


def header_lines(a: CellAnalysis, icones: bool = False) -> list[str]:
    c = a.location.cell
    linhas = [
        f"Coordenada informada: latitude {fmt(float(a.lat_in), 4)}; longitude {fmt(float(a.lon_in), 4)}",
        f"Célula do Atlas usada: ID {c.atlas_id}, centroide latitude {fmt(c.lat, 4)}; longitude {fmt(c.lon, 4)} "
        f"(a {fmt(a.location.distance_km, 1)} km do ponto)",
    ]
    if icones:
        linhas = [f"📍 {linhas[0]}", f"🧭 {linhas[1]}"]
    linhas += [f"{'❗ ' if icones else ''}Aviso: {w}" for w in a.location.warnings]
    return linhas


def reference_lines(a: CellAnalysis) -> list[str]:
    return [
        f"Atlas, anual: GHI (horizontal) {fmt(a.atlas[0, 0] / 1000, 2)} kWh/m²·dia; "
        f"Latitude Tilted {fmt(a.atlas[3, 0] / 1000, 2)} kWh/m²·dia.",
        f"Modelo × Atlas no plano da latitude (inclinação {fmt(a.reference.tilt_deg, 1)}°, azimute "
        f"{fmt(a.reference_azimuth, 0)}°): {fmt_pct(a.agreement_pct, 1, signed=True)} (anual).",
    ]


def model_line(a: CellAnalysis) -> str:
    nomes = {"haydavies": "Hay-Davies", "perez": "Perez", "isotropic": "isotrópico"}
    return (f"Modelo: albedo {fmt(a.albedo, 2)}; transposição {nomes[a.model.cfg.transposition]}; "
            f"decomposição Erbs; {a.model.cfg.n_classes} classes de claridade por mês; passo de "
            f"{a.model.cfg.dt_min} min.")


def model_json(a: CellAnalysis) -> dict:
    return {"parameters": a.model_parameters(), "versions": a.versions(),
            "c_m": _lista(a.model.c_m), "dni_deviation_pct": _lista(a.model.dni_dev_pct)}


def cell_json(a: CellAnalysis) -> dict:
    c = a.location.cell
    return {"input": {"latitude": float(a.lat_in), "longitude": float(a.lon_in)},
            "cell": {"atlas_id": c.atlas_id, "centroid_latitude": c.lat, "centroid_longitude": c.lon,
                     "distance_km": a.location.distance_km, "used_neighbor": a.location.used_neighbor},
            "warnings": list(a.location.warnings),
            "reference": {"atlas_ghi_annual_kwh": a.atlas[0, 0] / 1000, "atlas_latitude_tilted_annual_kwh": a.atlas[3, 0] / 1000,
                          "model_tilt_deg": a.reference.tilt_deg, "model_azimuth_deg": a.reference_azimuth,
                          "model_hsp_annual": a.reference.hsp_annual, "model_vs_atlas_pct": a.agreement_pct},
            "citation": {"text": citation_text(), "inpe": CITATION_INPE, "labren": CITATION_LABREN}}


# --- marcas e cores (lookup e size) ------------------------------------------------------------

# Cor da célula pelo quanto o valor fica atrás do melhor: até 5% verde, até 15% amarelo, acima vermelho.
LIMITE_VERDE_PCT, LIMITE_AMARELO_PCT = 5.0, 15.0
MARCA_MELHOR, MARCA_PIOR = "★", "✗"


def _cor_extra(extra_pct: float) -> tuple[str, ...]:
    if extra_pct <= 0:
        return ("green", "bold")
    if extra_pct <= LIMITE_VERDE_PCT:
        return ("green",)
    return ("yellow",) if extra_pct <= LIMITE_AMARELO_PCT else ("red",)


def _marca(item, melhor, pior) -> str:
    """Prefixo de uma célula: ★ no melhor, ✗ no pior, espaço nos demais (as colunas ficam alinhadas)."""
    return MARCA_MELHOR if item is melhor else MARCA_PIOR if item is pior else " "


def _cor_celula(item, melhor, pior, extra_pct: float) -> tuple[str, ...]:
    return ("red", "bold") if item is pior and item is not melhor else _cor_extra(extra_pct)


# --- lookup ------------------------------------------------------------------------------------

def _matriz_anual(planos: list[PlaneResult]) -> list[str]:
    """Orientações nas linhas, inclinações nas colunas, só a HSP anual (laje numa linha à parte)."""
    inclinados = [p for p in sem_espelhos(planos) if p.orientation]
    tilts = list(dict.fromkeys(p.tilt_deg for p in inclinados))
    por_plano = {(p.orientation, p.tilt_deg): p for p in inclinados}
    cab = [next(fmt_tilt_ambos(p) for p in inclinados if p.tilt_deg == t) for t in tilts]
    nomes = list(dict.fromkeys(p.orientation for p in inclinados))
    exibidos = sem_espelhos(planos)
    pior = min(exibidos, key=lambda p: p.hsp_annual, default=None)
    melhor = max(exibidos, key=lambda p: p.hsp_annual, default=None)
    # Cor pelo quanto a HSP fica abaixo da maior; os mesmos limites do kWp no `dimensionar`.
    cor = lambda p: _cor_celula(p, melhor, pior, (1.0 - p.hsp_annual / melhor.hsp_annual) * 100.0)
    celula = lambda p: f"{_marca(p, melhor, pior)} {fmt(p.hsp_annual, 2)}"
    L = []
    if tilts:
        rows = [[orient_name(n), *[celula(por_plano[(n, t)]) for t in tilts]] for n in nomes]
        pintar = lambda i, j, txt: cabecalho_ciano(i, j, txt) if i < 0 or j == 0 else paint(txt, *cor(por_plano[(nomes[i], tilts[j - 1])]))
        L.append(table(["Orientação ↓  Inclinação →", *cab], rows, pintar=pintar))
    laje = next((p for p in planos if p.orientation is None and p.tilt_deg == 0), None)
    if laje:
        L.append("Laje (0°, orientação irrelevante): " + paint(celula(laje).strip(), *cor(laje)))
    if exibidos:
        L += ["", f"📈 Faixa de HSP anual (kWh/m²·dia): "
                  + paint(f"{MARCA_MELHOR} máximo {fmt(melhor.hsp_annual, 2)} em {plane_label(melhor)}", "green", "bold") + "; "
                  + paint(f"{MARCA_PIOR} mínimo {fmt(pior.hsp_annual, 2)} em {plane_label(pior)}", "red", "bold")]
    return L


def lookup_text(a: CellAnalysis, verboso: bool = False) -> str:
    L = [paint("🌞 Consulta de irradiação", "bold"), "", *header_lines(a, icones=True), ""]
    planos = ([a.laje] if a.laje else []) + a.planes
    if verboso:
        L += [paint("🌎 Irradiação do Atlas (kWh/m²·dia)", "bold"), ""]
        rows = [[VARIAVEIS_ROTULO[v.code], *[fmt(x / 1000, 2) for x in a.atlas[k]]] for k, v in enumerate(VARIABLES)]
        L += [table(["", "Anual", *MESES], rows, pintar=cabecalho_ciano), ""]
        L += [model_line(a), *reference_lines(a), ""]
        L += [paint("🧮 Ajuste da difusa (c_m) e desvio do DNI do modelo em relação ao Atlas, por mês:", "bold"), "",
              table(["", *MESES], [["c_m", *[fmt(x, 3) for x in a.model.c_m]],
                                   ["desvio DNI", *[fmt_pct(x, 1, signed=True) for x in a.model.dni_dev_pct]]],
                    pintar=cabecalho_ciano), ""]
        L += [paint("📊 HSP nos planos (kWh/m²·dia, sem perdas)", "bold"), ""]
        rows = [[plane_label(p), fmt(p.hsp_annual, 2), *[fmt(x, 2) for x in p.hsp_monthly]] for p in sem_espelhos(planos)]
        L += [table(["Plano", "Anual", *MESES], rows, pintar=cabecalho_ciano), "", paint(FOOTER_EW, "dim"), ""]
    else:
        L += [paint("📊 HSP média anual nos planos (kWh/m²·dia, sem perdas)", "bold"), "", *_matriz_anual(planos), ""]
    L.append(citation_text())
    return "\n".join(L)


def _planes_json(planos: list[PlaneResult]) -> list[dict]:
    return [{"orientation": p.orientation, "azimuth_deg": p.azimuth, "tilt_deg": p.tilt_deg,
             "slope_pct": p.slope_pct, "hsp_annual": p.hsp_annual, "hsp_monthly": _lista(p.hsp_monthly)}
            for p in planos]


def lookup_json(a: CellAnalysis) -> dict:
    d = cell_json(a)
    d["atlas_kwh_per_m2_day"] = {v.code: {"annual": a.atlas[k, 0] / 1000, "monthly": _lista(a.atlas[k, 1:] / 1000)}
                                 for k, v in enumerate(VARIABLES)}
    d["model"] = model_json(a)
    d["planes"] = _planes_json(([a.laje] if a.laje else []) + a.planes)
    return d


# --- size --------------------------------------------------------------------------------------

@dataclass
class SizedPlane:
    plane: PlaneResult
    kwp: float
    extra_pct: float = 0.0
    modules: ModuleSizing | None = None


@dataclass
class Sizing:
    losses_pct: float
    shading_pct: float
    factor: float
    total_loss_pct: float
    rows: list[SizedPlane]  # laje (se houver) primeiro, depois as demais na ordem de cálculo
    best: SizedPlane
    worst: SizedPlane


def build_sizing(a: CellAnalysis, generation: float, losses: float, shading: float,
                 module_wp: float | None) -> Sizing:
    planos = ([a.laje] if a.laje else []) + a.planes
    fator = loss_factor(losses, shading)
    linhas = []
    for p in planos:
        e_ano = annual_energy(p.hsp_monthly)
        kwp = kwp_required(generation, e_ano, fator)
        mod = size_modules(kwp, e_ano, fator, module_wp) if module_wp else None
        linhas.append(SizedPlane(p, kwp, modules=mod))
    exibidos = [r for r in linhas if r.plane.orientation not in PARES_ESPELHADOS.values()]
    melhor = min(exibidos, key=lambda r: r.kwp)
    pior = max(exibidos, key=lambda r: r.kwp)
    for r in linhas:
        r.extra_pct = (r.kwp / melhor.kwp - 1.0) * 100.0
    return Sizing(losses, shading, fator, total_loss_pct(losses, shading), linhas, melhor, pior)


def _celula_kwp(r: SizedPlane, melhor: SizedPlane, pior: SizedPlane) -> str:
    return f"{_marca(r, melhor, pior)} {fmt(r.kwp, 2)}"  # a marca à esquerda mantém os números alinhados


def size_text(a: CellAnalysis, generation: float, sz: Sizing, module_wp: float | None,
              extra_warnings: list[str], verboso: bool = False) -> str:
    L = [paint("🌞 Dimensionamento fotovoltaico", "bold"), "", *header_lines(a, icones=True)]
    L += [f"❗ Aviso: {w}" for w in extra_warnings]
    L += ["", f"⚡ Geração desejada: {fmt_compact(generation)} kWh/mês",
          f"📉 Perdas: {fmt_compact(sz.losses_pct)}% do sistema + {fmt_compact(sz.shading_pct)}% de sombra "
          f"= {fmt_compact(sz.total_loss_pct)}% no total"]
    if verboso:
        L += ["", model_line(a), *reference_lines(a)]
    inclinados = [p for p in a.planes if p.orientation]
    tilts = list(dict.fromkeys(p.tilt_deg for p in inclinados))
    cab = [next(fmt_tilt_ambos(p) for p in inclinados if p.tilt_deg == t) for t in tilts]
    nomes = list(dict.fromkeys(p.orientation for p in sem_espelhos(inclinados)))
    por_plano = {(r.plane.orientation, r.plane.tilt_deg): r for r in sz.rows if r.plane.orientation}
    laje = next((r for r in sz.rows if r.plane.orientation is None and r.plane.tilt_deg == 0), None)
    b, w = sz.best, sz.worst
    _cor_item = lambda r: _cor_celula(r, b, w, r.extra_pct)
    L += ["", paint("kWp necessário por orientação e inclinação (menor = melhor)", "bold"), ""]
    if tilts:
        rows = [[orient_name(n), *[_celula_kwp(por_plano[(n, t)], b, w) for t in tilts]] for n in nomes]
        pintar = lambda i, j, txt: cabecalho_ciano(i, j, txt) if i < 0 or j == 0 else paint(txt, *_cor_item(por_plano[(nomes[i], tilts[j - 1])]))
        L.append(table(["Orientação ↓  Inclinação →", *cab], rows, pintar=pintar))
    if laje:
        L.append(f"Laje (0°, orientação irrelevante): " + paint(_celula_kwp(laje, b, w).strip(), *_cor_item(laje)))
    L += ["", f"📈 Faixa de kWp: " + paint(f"{MARCA_MELHOR} mínimo {fmt(b.kwp, 2)} em {plane_label(b.plane)}", "green", "bold") + "; "
          + paint(f"{MARCA_PIOR} máximo {fmt(w.kwp, 2)} em {plane_label(w.plane)}", "red", "bold")]
    if module_wp:
        L += ["", f"🔆 Com módulos de {fmt_compact(module_wp)} Wp: número de módulos / kWp instalado / geração estimada (kWh/mês)", ""]
        if tilts:
            rows = [[orient_name(n), *[f"{por_plano[(n, t)].modules.modules} / {fmt(por_plano[(n, t)].modules.kwp_installed, 2)} / {fmt(por_plano[(n, t)].modules.generation_month_kwh, 0)}" for t in tilts]] for n in nomes]
            L.append(table(["Orientação ↓  Inclinação →", *cab], rows, pintar=cabecalho_ciano))
        if laje:
            m = laje.modules
            L.append(f"Laje: {m.modules} / {fmt(m.kwp_installed, 2)} / {fmt(m.generation_month_kwh, 0)}")
    if verboso:
        L += ["", paint("📊 HSP média anual nos planos (kWh/m²·dia, sem perdas)", "bold"), "", *_matriz_anual(([a.laje] if a.laje else []) + a.planes)]
    L += ["", paint(FOOTER_PERDAS, "dim")]
    if verboso:
        L.append(paint(FOOTER_EW, "dim"))
    L += ["", citation_text()]
    return "\n".join(L)


def size_json(a: CellAnalysis, generation: float, sz: Sizing, module_wp: float | None,
              extra_warnings: list[str]) -> dict:
    d = cell_json(a)
    d["warnings"] += extra_warnings
    d["input"].update({"generation_kwh_per_month": generation, "system_loss_pct": sz.losses_pct,
                       "shading_loss_pct": sz.shading_pct, "module_wp": module_wp})
    d["model"] = model_json(a)
    d["total_loss_pct"] = sz.total_loss_pct
    d["loss_factor"] = sz.factor
    d["planes"] = []
    for r in sz.rows:
        item = _planes_json([r.plane])[0]
        item.update({"annual_energy_kwh_per_kwp": annual_energy(r.plane.hsp_monthly), "kwp": r.kwp,
                     "extra_vs_best_pct": r.extra_pct, "is_best": r is sz.best, "is_worst": r is sz.worst})
        if r.modules:
            item.update({"modules": r.modules.modules, "kwp_installed": r.modules.kwp_installed,
                         "estimated_generation_kwh_per_month": r.modules.generation_month_kwh})
        d["planes"].append(item)
    d["footer"] = {"losses": FOOTER_PERDAS, "east_west": FOOTER_EW}
    return d
