"""Validação do modelo contra a Latitude Tilted do Atlas (README.md#validação-contra-o-atlas).

Protocolo: amostras estratificadas com semente fixa (calibração C e teste T disjuntos),
erro relativo e = (modelo − Atlas)/Atlas no plano de inclinação |lat| e azimute 0,
métricas de viés, MAE, P95 e máximo, e critério de aceite no conjunto T.
Nada aqui grava a lista de IDs das amostras: ela é regenerada pela semente.
"""

import json
import os
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass, replace
from pathlib import Path

import numpy as np

from hsp.db import AtlasArrays, load_all
from hsp.model.engine import CellInputs, ModelConfig, build_cell_model

SEED = 2017
LAT_BAND_DEG = 4.0
N_LON_BANDS = 3
N_C, N_T, N_T2 = 300, 2000, 2000
RJ_BOX = (-23.4, -20.7, -44.9, -40.9)  # lat_min, lat_max, lon_min, lon_max
RJ_MIN_CELLS = 20

BASE = ModelConfig()

# Critério de aceite no conjunto de teste (README.md#validação-contra-o-atlas).
CRITERIA = {
    "anual |viés|": 0.02, "anual MAE": 0.03, "anual P95": 0.05,
    "mês MAE": 0.05, "mês P95": 0.10, "faixa de latitude |viés anual|": 0.03,
}


@dataclass(frozen=True)
class Job:
    """Uma configuração a avaliar: `cfg` reconstrói a célula; o resto só muda o plano."""

    cfg: ModelConfig = BASE
    azimuth: float = 0.0
    albedo: float | None = None
    transposition: str | None = None


# --- amostragem -------------------------------------------------------------------------------

def _strata(atlas: AtlasArrays) -> np.ndarray:
    banda_lat = np.floor(atlas.lat / LAT_BAND_DEG).astype(int)
    lo, hi = atlas.lon.min(), atlas.lon.max()
    banda_lon = np.minimum(((atlas.lon - lo) / ((hi - lo) / N_LON_BANDS)).astype(int), N_LON_BANDS - 1)
    return banda_lat * 10 + banda_lon


def _allocate(sizes: dict[int, int], total: int) -> dict[int, int]:
    """Alocação proporcional (maior resto), com ao menos 1 célula por estrato não vazio."""
    soma = sum(sizes.values())
    quotas = {k: total * v / soma for k, v in sizes.items()}
    aloc = {k: max(1, int(q)) for k, q in quotas.items()}
    while sum(aloc.values()) < total:
        k = max(quotas, key=lambda k: quotas[k] - aloc[k])
        aloc[k] += 1
    while sum(aloc.values()) > total:
        k = max((k for k in aloc if aloc[k] > 1), key=lambda k: aloc[k] - quotas[k])
        aloc[k] -= 1
    return {k: min(v, sizes[k]) for k, v in aloc.items()}


def _draw(rng, strata: np.ndarray, elegiveis: np.ndarray, total: int) -> np.ndarray:
    por_estrato = {int(k): elegiveis[strata[elegiveis] == k] for k in np.unique(strata[elegiveis])}
    aloc = _allocate({k: len(v) for k, v in por_estrato.items()}, total)
    escolhidas = [rng.permutation(por_estrato[k])[:aloc[k]] for k in sorted(por_estrato)]
    return np.sort(np.concatenate(escolhidas))


def in_rj(atlas: AtlasArrays) -> np.ndarray:
    la0, la1, lo0, lo1 = RJ_BOX
    return (atlas.lat >= la0) & (atlas.lat <= la1) & (atlas.lon >= lo0) & (atlas.lon <= lo1)


def draw_samples(atlas: AtlasArrays) -> tuple[np.ndarray, np.ndarray]:
    """Índices (nas arrays do Atlas) das amostras C e T, disjuntas, só com latitude ≤ 0.

    Estratos: faixas de 4° de latitude × 3 faixas iguais de longitude. Semente fixa.
    Garante ≥ 20 células do RJ em T trocando células aleatórias de T por células do RJ
    só se o sorteio proporcional ficar abaixo disso.
    """
    rng = np.random.default_rng(SEED)
    strata = _strata(atlas)
    elegiveis = np.flatnonzero(atlas.lat <= 0.0)
    c = _draw(rng, strata, elegiveis, N_C)
    resto = np.setdiff1d(elegiveis, c)
    t = _draw(rng, strata, resto, N_T)
    rj = in_rj(atlas)
    faltam = RJ_MIN_CELLS - int(rj[t].sum())
    if faltam > 0:
        candidatas = rng.permutation(np.setdiff1d(resto[rj[resto]], t))[:faltam]
        trocar = rng.permutation(t[~rj[t]])[:faltam]
        t = np.sort(np.concatenate([np.setdiff1d(t, trocar), candidatas]))
    return c, t


def draw_test2(atlas: AtlasArrays) -> np.ndarray:
    """Segundo conjunto de teste (T2): disjunto de C e T, mesma estratificação, semente SEED + 1.

    Criado depois que T foi consumido (decisão de trocar o modelo de transposição); C e T
    continuam exatamente os mesmos sorteios. Também garante ≥ 20 células do RJ.
    """
    c, t = draw_samples(atlas)
    rng = np.random.default_rng(SEED + 1)
    resto = np.setdiff1d(np.flatnonzero(atlas.lat <= 0.0), np.union1d(c, t))
    t2 = _draw(rng, _strata(atlas), resto, N_T2)
    rj = in_rj(atlas)
    faltam = RJ_MIN_CELLS - int(rj[t2].sum())
    if faltam > 0:
        candidatas = rng.permutation(np.setdiff1d(resto[rj[resto]], t2))[:faltam]
        trocar = rng.permutation(t2[~rj[t2]])[:faltam]
        t2 = np.sort(np.concatenate([np.setdiff1d(t2, trocar), candidatas]))
    return t2


# --- avaliação --------------------------------------------------------------------------------

_ATLAS: AtlasArrays | None = None


def _init_worker(db_path: str) -> None:
    global _ATLAS
    _ATLAS = load_all(Path(db_path))


def _eval_cell(args):
    idx, jobs, with_diag = args
    a = _ATLAS
    inp = CellInputs(float(a.lat[idx]), float(a.lon[idx]), a.values[idx, 0, 1:].astype(float),
                     a.values[idx, 1, 1:].astype(float), a.values[idx, 2, 1:].astype(float))
    tilt = abs(inp.lat)
    t0 = time.perf_counter()
    modelos, out, diag = {}, {}, None
    try:
        for nome, job in jobs.items():
            if job.cfg not in modelos:
                modelos[job.cfg] = build_cell_model(inp, job.cfg)
            m = modelos[job.cfg]
            out[nome] = m.hsp(tilt, job.azimuth, job.albedo, job.transposition)
            if with_diag and diag is None:
                diag = {"c_m": m.c_m, "dni_dev": m.dni_dev_pct, "kbar": m.kbar, "gamma": m.gamma}
    except Exception as e:  # registra a falha; nunca descarta em silêncio
        return idx, None, None, f"{type(e).__name__}: {e}", time.perf_counter() - t0
    return idx, out, diag, None, time.perf_counter() - t0


def evaluate(db_path: Path, atlas: AtlasArrays, indices: np.ndarray, jobs: dict[str, Job],
             with_diag: bool = False, workers: int | None = None):
    """Roda `jobs` em cada célula de `indices`, em paralelo.

    Retorna (hsp, diag, falhas, tempos): `hsp[nome]` é (n, 12) kWh/m²·dia na ordem de `indices`.
    """
    workers = workers or max(1, (os.cpu_count() or 2) - 1)
    tarefas = [(int(i), jobs, with_diag) for i in indices]
    with ProcessPoolExecutor(workers, initializer=_init_worker, initargs=(str(db_path),)) as ex:
        resultados = list(ex.map(_eval_cell, tarefas, chunksize=8))
    ok = [r for r in resultados if r[1] is not None]
    falhas = [(r[0], r[3]) for r in resultados if r[1] is None]
    hsp = {nome: np.array([r[1][nome] for r in ok]) for nome in jobs}
    diag = None
    if with_diag and ok:
        diag = {k: np.array([r[2][k] for r in ok]) for k in ok[0][2]}
    return hsp, diag, falhas, np.array([r[4] for r in resultados]), np.array([r[0] for r in ok])


# --- métricas ---------------------------------------------------------------------------------

def rel_errors(model_monthly: np.ndarray, atlas: AtlasArrays, rows: np.ndarray) -> np.ndarray:
    """Erro relativo (n, 13): coluna 0 = anual (média simples dos meses do modelo × ANNUAL do Atlas)."""
    ref = atlas.var("LAT_TILT")[rows] / 1000.0
    modelo = np.column_stack([model_monthly.mean(axis=1), model_monthly])
    return (modelo - ref) / ref


def stats(e: np.ndarray) -> dict[str, float]:
    a = np.abs(e)
    return {"viés": float(e.mean()), "MAE": float(a.mean()), "P95": float(np.percentile(a, 95)),
            "máx": float(a.max()), "n": int(e.size)}


def metrics_table(e: np.ndarray) -> dict[str, dict[str, float]]:
    """Estatísticas do anual e de cada mês a partir de e (n, 13)."""
    return {"anual" if m == 0 else f"mês {m}": stats(e[:, m]) for m in range(13)}


def acceptance(e: np.ndarray, lat: np.ndarray) -> tuple[bool, list[tuple[str, float, float, bool]]]:
    """Aplica o critério de aceite (README.md#validação-contra-o-atlas) ao conjunto T. Retorna (aprovado, linhas)."""
    linhas = []
    anual = stats(e[:, 0])
    linhas.append(("anual |viés|", abs(anual["viés"]), CRITERIA["anual |viés|"], abs(anual["viés"]) <= CRITERIA["anual |viés|"]))
    linhas.append(("anual MAE", anual["MAE"], CRITERIA["anual MAE"], anual["MAE"] <= CRITERIA["anual MAE"]))
    linhas.append(("anual P95", anual["P95"], CRITERIA["anual P95"], anual["P95"] <= CRITERIA["anual P95"]))
    for m in range(1, 13):
        s = stats(e[:, m])
        linhas.append((f"mês {m} MAE", s["MAE"], CRITERIA["mês MAE"], s["MAE"] <= CRITERIA["mês MAE"]))
        linhas.append((f"mês {m} P95", s["P95"], CRITERIA["mês P95"], s["P95"] <= CRITERIA["mês P95"]))
    banda = np.floor(lat / LAT_BAND_DEG).astype(int)
    for b in np.unique(banda):
        v = abs(float(e[banda == b, 0].mean()))
        linhas.append((f"faixa {int(b) * 4}° a {int(b) * 4 + 4}° |viés anual| (n={int((banda == b).sum())})",
                       v, CRITERIA["faixa de latitude |viés anual|"], v <= CRITERIA["faixa de latitude |viés anual|"]))
    return all(l[3] for l in linhas), linhas


def by_lat_band(e: np.ndarray, lat: np.ndarray) -> dict[str, dict[str, float]]:
    banda = np.floor(lat / LAT_BAND_DEG).astype(int)
    return {f"{int(b) * 4}° a {int(b) * 4 + 4}°": stats(e[banda == b, 0]) for b in np.unique(banda)}


# --- execução e relatório (python -m hsp.validation ...) ---------------------------------------

REPORTS = Path("reports")
BASE_MODEL = BASE.transposition
SETS = ("T", "T2")


def _band_json(e, lat):
    return {k: v for k, v in by_lat_band(e, lat).items()}


def _pcts(x):
    q = (1, 5, 25, 50, 75, 95, 99)
    return dict(zip(map(str, q), np.percentile(x, q).tolist()))


def run_calibration(db_path: Path, workers: int | None = None) -> dict:
    """Sensibilidades (README.md#validação-contra-o-atlas) no conjunto C, comparação de transposições e hemisfério norte."""
    atlas = load_all(db_path)
    c, _ = draw_samples(atlas)
    jobs = {"base": Job()}
    for n in (1, 5, 20):
        jobs[f"N={n}"] = Job(cfg=replace(BASE, n_classes=n))
    jobs["Δt=5 min"] = Job(cfg=replace(BASE, dt_min=5))
    for al in (0.15, 0.25):
        jobs[f"albedo={al:.2f}"] = Job(albedo=al)
    jobs["erbs_driesse"] = Job(cfg=replace(BASE, decomposition="erbs_driesse"))
    outros = [m for m in ("haydavies", "perez", "isotropic") if m != BASE_MODEL]
    for tr in outros:
        jobs[tr] = Job(transposition=tr)
    hsp, diag, falhas, tempos, rows = evaluate(db_path, atlas, c, jobs, with_diag=True, workers=workers)

    out = {"modelo_base": BASE_MODEL, "n_celulas_C": int(len(rows)), "falhas_C": [m for _, m in falhas],
           "sensibilidade": {}, "por_modelo": {}}
    for nome in jobs:
        e = rel_errors(hsp[nome], atlas, rows)
        out["sensibilidade"][nome] = {"anual": stats(e[:, 0]),
                                      "mes_MAE_max": max(stats(e[:, m])["MAE"] for m in range(1, 13)),
                                      "mes_P95_max": max(stats(e[:, m])["P95"] for m in range(1, 13))}
    rj_c = in_rj(atlas)[rows]
    for nome, rotulo in [("base", BASE_MODEL)] + [(m, m) for m in outros]:
        e = rel_errors(hsp[nome], atlas, rows)
        ok, linhas = acceptance(e, atlas.lat[rows])
        out["por_modelo"][rotulo] = {
            "metricas": metrics_table(e), "faixas": _band_json(e, atlas.lat[rows]),
            "viés_mensal": [float(e[:, m].mean()) for m in range(1, 13)],
            "criterio_informativo_aprovado": ok,
            "reprovados": [(l[0], l[1]) for l in linhas if not l[3]],
            "RJ": stats(e[rj_c, 0]) if rj_c.sum() else None,
        }
    out["diagnostico_C"] = {
        "c_m_percentis": _pcts(diag["c_m"]), "c_m_min_max": [float(diag["c_m"].min()), float(diag["c_m"].max())],
        "dni_dev_percentis_pct": _pcts(diag["dni_dev"]),
        "kbar_max": float(diag["kbar"].max()), "kbar_acima_0_7": int((diag["kbar"] > 0.7).sum()),
    }

    norte = np.flatnonzero(atlas.lat > 0)
    jn = {}
    for rotulo in ("haydavies", "perez", "isotropic"):
        tr = None if rotulo == BASE_MODEL else rotulo
        jn[f"{rotulo}_az0"] = Job(azimuth=0.0, transposition=tr)
        jn[f"{rotulo}_az180"] = Job(azimuth=180.0, transposition=tr)
    h, _, f, _, rn = evaluate(db_path, atlas, norte, jn, workers=workers)
    out["norte"] = {"n_celulas": int(len(rn)), "falhas": [m for _, m in f],
                    "inclinacao_max_graus": float(np.abs(atlas.lat[norte]).max()), "modelos": {}}
    for nome in jn:
        e = rel_errors(h[nome], atlas, rn)
        out["norte"]["modelos"][nome] = {"viés_mensal": [float(e[:, m].mean()) for m in range(1, 13)],
                                         "MAE_mensal": [float(np.abs(e[:, m]).mean()) for m in range(1, 13)],
                                         "viés_anual": float(e[:, 0].mean()), "MAE_anual": float(np.abs(e[:, 0]).mean())}
    b = BASE_MODEL
    dif = (h[f"{b}_az0"] - h[f"{b}_az180"]) / h[f"{b}_az180"]
    out["norte"]["diferenca_modelo_az0_vs_az180_pct"] = {
        "mensal_media": (dif.mean(axis=0) * 100).tolist(), "anual_media": float(dif.mean() * 100),
        "max_abs": float(np.abs(dif).max() * 100)}
    return out


def run_test(db_path: Path, conjunto: str, transposition: str = BASE_MODEL, allow_rerun: bool = False,
             workers: int | None = None) -> dict:
    """Roda um conjunto de teste (T ou T2) UMA vez, com o modelo congelado. Recusa repetir."""
    REPORTS.mkdir(exist_ok=True)
    marcador = REPORTS / f"{conjunto}_consumed.json"
    if marcador.exists() and not allow_rerun:
        raise SystemExit(f"O conjunto {conjunto} já foi consumido ({marcador}). Reusá-lo invalida o teste "
                         "cego; defina um novo conjunto de teste ou use --allow-rerun e declare o consumo.")
    atlas = load_all(db_path)
    idx = draw_samples(atlas)[1] if conjunto == "T" else draw_test2(atlas)
    job = Job(transposition=None if transposition == BASE_MODEL else transposition)
    hsp, diag, falhas, tempos, rows = evaluate(db_path, atlas, idx, {"t": job}, with_diag=True, workers=workers)
    e = rel_errors(hsp["t"], atlas, rows)
    ok, linhas = acceptance(e, atlas.lat[rows])
    rj = in_rj(atlas)[rows]
    res = {"conjunto": conjunto, "transposicao": transposition, "n_celulas": int(len(rows)),
           "falhas": [m for _, m in falhas], "aprovado": ok,
           "criterio": [{"item": l[0], "valor": l[1], "limite": l[2], "ok": l[3]} for l in linhas],
           "metricas": metrics_table(e), "faixas": _band_json(e, atlas.lat[rows]),
           "RJ": {"n_celulas": int(rj.sum()), **stats(e[rj, 0])} if rj.any() else None,
           "viés_mensal": [float(e[:, m].mean()) for m in range(1, 13)],
           "c_m_percentis": _pcts(diag["c_m"]), "dni_dev_percentis_pct": _pcts(diag["dni_dev"]),
           "kbar_acima_0_7": int((diag["kbar"] > 0.7).sum()),
           "tempo_medio_por_celula_s": float(tempos.mean())}
    marcador.write_text(json.dumps({"consumido_com": transposition, "n": res["n_celulas"]}))
    return res


def run_timing(db_path: Path) -> dict:
    """Tempo de uma consulta completa: modelo da célula + planos padrão + plano de referência."""
    atlas = load_all(db_path)
    k = int(np.argmin((atlas.lat + 22.97) ** 2 + (atlas.lon + 43.18) ** 2))
    inp = CellInputs(float(atlas.lat[k]), float(atlas.lon[k]), atlas.values[k, 0, 1:].astype(float),
                     atlas.values[k, 1, 1:].astype(float), atlas.values[k, 2, 1:].astype(float))
    from hsp.planes import DEFAULT_TILTS_DEG, ORIENTATIONS
    tempos = []
    for _ in range(3):
        t0 = time.perf_counter()
        m = build_cell_model(inp)
        t1 = time.perf_counter()
        for tilt in DEFAULT_TILTS_DEG:
            for az in (ORIENTATIONS.values() if tilt > 0 else (0.0,)):
                m.hsp(tilt, az)
        m.hsp(abs(inp.lat), 0.0)  # plano de referência para a concordância modelo × Atlas
        tempos.append((t1 - t0, time.perf_counter() - t1))
    return {"modelo_celula_s": [t[0] for t in tempos], "planos_s": [t[1] for t in tempos],
            "total_s": [sum(t) for t in tempos], "n_planos": sum(8 if t > 0 else 1 for t in DEFAULT_TILTS_DEG) + 1}


def _pct(x, d=2, signed=False):
    from hsp.format import fmt_pct
    return fmt_pct(x * 100.0, d, signed)


def _teste_md(L, teste, titulo):
    L += [titulo, "",
          f"Células: {teste.get('n_celulas', teste.get('n_celulas_T'))}; falhas do modelo: {len(teste['falhas'])}. "
          f"**Critério de aceite: {'APROVADO' if teste['aprovado'] else 'REPROVADO'}.**", "",
          "| Item | valor | limite | |", "|---|---|---|---|"]
    for l in teste["criterio"]:
        L.append(f"| {l['item'].replace('|viés|', 'viés abs.')} | {_pct(l['valor'])} | {_pct(l['limite'], 0)} | {'ok' if l['ok'] else '**falha**'} |")
    L += ["", "| | viés | MAE | P95 | máx |", "|---|---|---|---|---|"]
    for k, s in teste["metricas"].items():
        L.append(f"| {k} | {_pct(s['viés'], signed=True)} | {_pct(s['MAE'])} | {_pct(s['P95'])} | {_pct(s['máx'])} |")
    L += ["", "Viés anual por faixa de latitude: " + "; ".join(f"{k}: {_pct(v['viés'], 2, True)} (n={v['n']})" for k, v in teste["faixas"].items()) + ".",
          f"Caixa do RJ ({teste['RJ']['n_celulas']} células): viés {_pct(teste['RJ']['viés'], 2, True)}, P95 {_pct(teste['RJ']['P95'])}, máx {_pct(teste['RJ']['máx'])}.", ""]


def make_report(diagnostico: dict | None = None) -> str:
    """Relatório do gate 3 (markdown, pt-BR) a partir dos JSON de `reports/`. Não contém IDs de células."""
    from hsp.format import fmt
    ler = lambda nome: json.loads((REPORTS / nome).read_text()) if (REPORTS / nome).exists() else None
    cal, tempo = ler("gate3_calibracao.json"), ler("gate3_tempo.json")
    t_perez, t2 = ler("gate3_teste_T_perez.json"), ler("gate3_teste_T2.json")
    base = cal["modelo_base"]
    meses = "jan fev mar abr mai jun jul ago set out nov dez".split()
    L = ["# Relatório do gate 3: modelo de irradiação no plano e validação", "",
         "Dados: Atlas Brasileiro de Energia Solar, INPE, 2017 (LABREN/CCST/INPE). Este arquivo fica em `reports/` (ignorado pelo git) e só traz métricas agregadas.", ""]
    L += ["## 1. Protocolo e histórico", "",
          f"Semente fixa {SEED}; estratos de {int(LAT_BAND_DEG)}° de latitude × {N_LON_BANDS} faixas de longitude; C = {N_C} células (calibração), "
          f"T = {N_T} e T2 = {N_T2} (testes), todos disjuntos e só com latitude ≤ 0. Erro relativo e = (modelo − Atlas)/Atlas da Latitude Tilted, "
          "plano com inclinação |lat| e azimute 0; o anual do modelo é a média simples dos 12 meses.", "",
          "Histórico: o conjunto T foi rodado uma vez com o Perez congelado (seção 8) e reprovou só a faixa 36°–32°S. "
          "Por decisão do usuário o modelo de transposição passou a ser **Hay-Davies**; T foi declarado **consumido** e um novo conjunto T2 "
          "(disjunto de C e T) foi rodado uma única vez (seção 9). As sensibilidades da seção 3 foram refeitas em C com o Hay-Davies.", ""]
    L += [f"## 2. Calibração (conjunto C), modelo {base}", "", "| | viés | MAE | P95 | máx |", "|---|---|---|---|---|"]
    for k, s in cal["por_modelo"][base]["metricas"].items():
        L.append(f"| {k} | {_pct(s['viés'], signed=True)} | {_pct(s['MAE'])} | {_pct(s['P95'])} | {_pct(s['máx'])} |")
    L += ["", f"Falhas do modelo em C: {len(cal['falhas_C'])}.", ""]
    L += ["## 3. Sensibilidades (somente C, uma de cada vez a partir do padrão)", "",
          "| Configuração | viés anual | MAE anual | P95 anual | máx anual | MAE mensal máx | P95 mensal máx |", "|---|---|---|---|---|---|---|"]
    for k, v in cal["sensibilidade"].items():
        a = v["anual"]
        L.append(f"| {k} | {_pct(a['viés'], signed=True)} | {_pct(a['MAE'])} | {_pct(a['P95'])} | {_pct(a['máx'])} | {_pct(v['mes_MAE_max'])} | {_pct(v['mes_P95_max'])} |")
    L.append("")
    L += ["## 4. Transposição: comparação em C", "",
          "| Modelo | viés anual | MAE anual | viés mensal (jan..dez) | critério em C |", "|---|---|---|---|---|"]
    for m, d in cal["por_modelo"].items():
        a = d["metricas"]["anual"]
        L.append(f"| {m} | {_pct(a['viés'], signed=True)} | {_pct(a['MAE'])} | " + " ".join(fmt(x * 100, 1, True) for x in d["viés_mensal"]) +
                 f" | {'aprova' if d['criterio_informativo_aprovado'] else 'reprova (faixa mais ao sul, n=1)'} |")
    L += ["", "Viés anual por faixa de latitude em C:", "", "| Faixa | " + " | ".join(cal["por_modelo"]) + " |", "|---|" + "---|" * len(cal["por_modelo"])]
    for faixa in cal["por_modelo"][base]["faixas"]:
        L.append(f"| {faixa} | " + " | ".join(_pct(cal["por_modelo"][m]["faixas"][faixa]["viés"], signed=True) for m in cal["por_modelo"]) + " |")
    L.append("")
    n = cal["norte"]
    nb, n0, n180 = n["modelos"], f"{base}_az0", f"{base}_az180"
    L += [f"## 5. Hemisfério norte ({fmt(n['n_celulas'], 0)} células com latitude > 0; fora de C, T e T2)", "",
          f"Inclinação |lat| de no máximo {fmt(n['inclinacao_max_graus'], 2)}°. Viés mensal do modelo {base} contra o Atlas (jan..dez):", "",
          "| Azimute | " + " | ".join(meses) + " | anual |", "|---|" + "---|" * 13]
    for nome, rot in ((n0, "0 (norte)"), (n180, "180 (sul)")):
        m = nb[nome]
        L.append(f"| {rot} | " + " | ".join(fmt(x * 100, 2, True) for x in m["viés_mensal"]) + f" | {fmt(m['viés_anual'] * 100, 2, True)} |")
    dif = n["diferenca_modelo_az0_vs_az180_pct"]
    L += ["", f"**Conclusão: o Atlas usou o plano voltado ao sul (azimute 180, em direção ao equador) nas células com latitude > 0.** "
          f"Com azimute 180 o viés mensal fica em até {fmt(max(abs(x) for x in nb[n180]['viés_mensal']) * 100, 2)}%; "
          f"com azimute 0 chega a {fmt(max(abs(x) for x in nb[n0]['viés_mensal']) * 100, 2)}%, com padrão sazonal. "
          f"A diferença é conclusiva mês a mês (o modelo dá {fmt(dif['mensal_media'][0], 1, True)}% em janeiro e {fmt(dif['mensal_media'][5], 1, True)}% em junho entre os dois azimutes), "
          f"mas no anual os dois azimutes diferem só {fmt(abs(dif['anual_media']), 2)}%: o anual sozinho seria inconclusivo, pois a inclinação é ≤ 5,35°. "
          "Essas células não entram no critério de aceite.", ""]
    d = cal["diagnostico_C"]
    L += ["## 6. c_m (ajuste mensal da difusa) e desvio de DNI (conjunto C)", "",
          "| Percentil | 1 | 5 | 25 | 50 | 75 | 95 | 99 |", "|---|---|---|---|---|---|---|---|",
          "| c_m | " + " | ".join(fmt(d["c_m_percentis"][k], 3) for k in ("1", "5", "25", "50", "75", "95", "99")) + " |",
          "| desvio de DNI (%) | " + " | ".join(fmt(d["dni_dev_percentis_pct"][k], 1, True) for k in ("1", "5", "25", "50", "75", "95", "99")) + " |", "",
          "c_m < 1 em quase todos os casos: a decomposição de Erbs superestima a difusa em relação ao Atlas. "
          "O desvio de DNI tem mediana ≈ 0 e cauda positiva; o relatório de importação do `hsp importar` lista os valores do Atlas com cosseno zenital implícito fora de (0, 1), "
          "o que torna o DNI do Atlas pouco confiável nessas células. K̄T máximo em C: " + fmt(d["kbar_max"], 3) + " (" + str(d["kbar_acima_0_7"]) + " valores acima de 0,7).", ""]
    L += ["## 7. Tempos medidos", "",
          f"Consulta completa (modelo da célula + {tempo['n_planos']} planos: 8 orientações × 5 inclinações, laje e plano de referência), Rio de Janeiro, 3 execuções: "
          f"{', '.join(fmt(x, 2) for x in tempo['total_s'])} s (modelo da célula {fmt(sum(tempo['modelo_celula_s']) / 3, 2)} s; planos {fmt(sum(tempo['planos_s']) / 3, 2)} s). Meta: ≤ 10 s.", ""]
    if t_perez:
        _teste_md(L, t_perez, "## 8. Conjunto T (CONSUMIDO), modelo perez, rodado uma vez")
        if diagnostico:
            L += ["Diagnóstico da faixa 36°–32°S (células fora de C e T):", ""] + [f"- {x}" for x in diagnostico["linhas"]] + [""]
    if t2:
        _teste_md(L, t2, f"## 9. Conjunto T2, modelo {t2['transposicao']}, rodado uma vez")
    L += ["## 10. Defaults recomendados", "",
          f"N = 10 classes; Δt = 15 min; albedo 0,20; decomposição `erbs`; transposição `{base}`.", ""]
    return "\n".join(L)


def main(argv=None) -> int:
    import argparse
    p = argparse.ArgumentParser(prog="python -m hsp.validation")
    p.add_argument("etapa", choices=["calibracao", "teste", "tempo", "relatorio"])
    p.add_argument("--db", type=Path, default=Path("hsp.db"))
    p.add_argument("--set", dest="conjunto", default="T2", choices=SETS)
    p.add_argument("--transposition", default=BASE_MODEL, choices=["perez", "haydavies", "isotropic"])
    p.add_argument("--allow-rerun", action="store_true")
    p.add_argument("--workers", type=int)
    a = p.parse_args(argv)
    REPORTS.mkdir(exist_ok=True)
    if a.etapa == "relatorio":
        arq = REPORTS / "gate3_relatorio.md"
        diag = REPORTS / "gate3_diagnostico.json"
        arq.write_text(make_report(json.loads(diag.read_text()) if diag.exists() else None))
        print(f"gravado em {arq}")
        return 0
    if a.etapa == "calibracao":
        res = run_calibration(a.db, a.workers); arq = REPORTS / "gate3_calibracao.json"
    elif a.etapa == "teste":
        res = run_test(a.db, a.conjunto, a.transposition, a.allow_rerun, a.workers)
        arq = REPORTS / f"gate3_teste_{a.conjunto}.json"
    else:
        res = run_timing(a.db); arq = REPORTS / "gate3_tempo.json"
    arq.write_text(json.dumps(res, indent=1, ensure_ascii=False))
    print(f"gravado em {arq}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
