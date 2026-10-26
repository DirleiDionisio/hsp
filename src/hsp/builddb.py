"""Leitura, validação e escrita do banco SQLite a partir dos CSV do Atlas.

Ver README.md#hsp-importar-pasta e docs/banco-e-grade.md.
"""

import csv
import hashlib
import io
import os
import re
import sqlite3
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

import numpy as np

from hsp import __version__
from hsp.atlas import EXPECTED_HEADER, VARIABLES, Expectations, Variable
from hsp.citation import (
    CITATION_INPE,
    CITATION_LABREN,
    DOWNLOAD_URL,
    LICENSE_DATA,
    SOURCE_DESCRIPTION,
)
from hsp.errors import HspError
from hsp.format import fmt_int
from hsp.report import ImportReport, build_report

MAX_LISTED = 20
INT_RE = re.compile(r"^-?\d+$")
SHAPEFILE_SUFFIXES = {".shp", ".dbf", ".shx"}

DOWNLOAD_HELP = (
    f"Baixe em {DOWNLOAD_URL}, seção 'Database download – ENTIRE BRAZIL', "
    "opção 'CSV format – Complete'."
)

SCHEMA = """
-- Células da grade do Atlas (centroides de polígonos de 0,1° × 0,1°).
CREATE TABLE cells (
    cell_key INTEGER PRIMARY KEY,      -- i * 1000 + j
    atlas_id INTEGER NOT NULL UNIQUE,  -- coluna ID dos CSV
    i        INTEGER NOT NULL,         -- índice em longitude
    j        INTEGER NOT NULL,         -- índice em latitude
    lat      REAL NOT NULL,            -- centroide, graus
    lon      REAL NOT NULL             -- centroide, graus
);

CREATE TABLE variables (
    id          INTEGER PRIMARY KEY,
    code        TEXT NOT NULL UNIQUE,  -- GHI, DHI, DNI, LAT_TILT
    name        TEXT NOT NULL,
    source_file TEXT NOT NULL,
    unit        TEXT NOT NULL
);

-- Valores originais do CSV, sem perda, em Wh/m²·dia (inteiros).
-- month: 0 = anual (coluna ANNUAL), 1 a 12 = janeiro a dezembro.
CREATE TABLE irradiation (
    cell_key    INTEGER NOT NULL REFERENCES cells (cell_key),
    variable_id INTEGER NOT NULL REFERENCES variables (id),
    month       INTEGER NOT NULL CHECK (month BETWEEN 0 AND 12),
    value_wh    INTEGER NOT NULL,
    PRIMARY KEY (cell_key, variable_id, month)
) WITHOUT ROWID;

-- Único lugar onde ocorre a conversão Wh → kWh: kWh/m²·dia = Wh/m²·dia / 1000.
CREATE VIEW irradiation_kwh AS
SELECT cell_key, variable_id, month, value_wh / 1000.0 AS value_kwh
FROM irradiation;

CREATE TABLE metadata (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


@dataclass
class RawTable:
    var: Variable
    sha256: str
    n_rows: int
    ids: list[int]
    lons: list[Decimal]
    lats: list[Decimal]
    values: np.ndarray  # (n, 13): ANNUAL, JAN..DEC


@dataclass
class Cells:
    """Células ordenadas por cell_key."""

    atlas_id: np.ndarray
    i: np.ndarray
    j: np.ndarray
    lat: np.ndarray
    lon: np.ndarray
    cell_key: np.ndarray
    lon0: Decimal
    lat0: Decimal
    step: Decimal
    nx: int
    ny: int


@dataclass
class BuildResult:
    db_path: Path
    report: ImportReport
    n_cells: int


class Problems:
    """Acumula problemas de dados por categoria; nunca descarta linhas em silêncio."""

    def __init__(self) -> None:
        self._by_cat: dict[str, list[str]] = {}

    def add(self, category: str, line: str) -> None:
        self._by_cat.setdefault(category, []).append(line)

    def raise_if_any(self) -> None:
        if not self._by_cat:
            return
        partes = []
        for cat, linhas in self._by_cat.items():
            partes.append(f"{cat} ({fmt_int(len(linhas))} ocorrência(s)):")
            partes.extend(f"  {x}" for x in linhas[:MAX_LISTED])
            if len(linhas) > MAX_LISTED:
                partes.append(f"  ... e mais {fmt_int(len(linhas) - MAX_LISTED)}.")
        partes.append("Importação abortada: nenhuma linha foi descartada e nenhum banco foi gravado.")
        raise HspError("\n".join(partes))


def _layout_help(data_dir: Path) -> str:
    arvore = "\n".join(f"  {data_dir.name}/{v.relpath}" for v in VARIABLES)
    return (
        f"{DOWNLOAD_HELP} Baixe as quatro bases (Global Horizontal Irradiation, Direct Normal "
        "Irradiation, Latitude Tilted Irradiation e Diffuse Irradiation) e descompacte no layout:\n"
        f"{arvore}\n"
        "Atenção: a janela de SHP tem os mesmos nomes; use a de CSV."
    )


def check_files(data_dir: Path) -> dict[str, Path]:
    """Confere a pasta e os quatro CSV. Retorna código → caminho."""
    if not data_dir.is_dir():
        raise HspError(
            f"Pasta {data_dir.name} não encontrada em {data_dir.resolve()}.\n{_layout_help(data_dir)}"
        )
    caminhos, erros = {}, []
    for var in VARIABLES:
        caminho = data_dir / var.folder / var.filename
        if caminho.is_file():
            caminhos[var.code] = caminho
            continue
        pasta = data_dir / var.folder
        tem_shp = pasta.is_dir() and any(
            p.suffix.lower() in SHAPEFILE_SUFFIXES for p in pasta.iterdir()
        )
        if tem_shp:
            erros.append(f"Encontrei um shapefile em {pasta}; baixe a versão CSV.")
        else:
            erros.append(
                f"Arquivo de {var.name} não encontrado em {caminho}. {DOWNLOAD_HELP}"
            )
    if erros:
        raise HspError("\n".join(erros))
    return caminhos


def read_table(var: Variable, path: Path, exp: Expectations, problems: Problems) -> RawTable:
    """Lê um CSV, checa cabeçalho, contagem e formato de cada linha."""
    bruto = path.read_bytes()
    sha = hashlib.sha256(bruto).hexdigest()
    try:
        texto = bruto.decode("utf-8")
    except UnicodeDecodeError as e:
        raise HspError(f"Arquivo {var.relpath} não está em UTF-8 ({e}).") from e

    leitor = csv.reader(io.StringIO(texto, newline=""), delimiter=";")
    cabecalho = next(leitor, None)
    if cabecalho != EXPECTED_HEADER:
        raise HspError(
            f"Cabeçalho inesperado em {var.relpath}.\n"
            f"  Esperado: {';'.join(EXPECTED_HEADER)}\n"
            f"  Encontrado: {';'.join(cabecalho or [])}"
        )

    ids, lons, lats, vals = [], [], [], []
    vistos: dict[int, int] = {}
    n_linhas = 0
    pref = f"Arquivo {var.relpath}"
    for linha in leitor:
        n_linhas += 1
        ln = leitor.line_num
        if len(linha) != len(EXPECTED_HEADER):
            problems.add(f"{pref}: número de campos diferente de {len(EXPECTED_HEADER)}",
                         f"linha {ln}: {len(linha)} campos")
            continue
        ok = True
        if not linha[0].isascii() or not linha[0].isdigit():
            problems.add(f"{pref}: ID não numérico", f"linha {ln}: '{linha[0]}'")
            ok = False
        coords = []
        for nome, campo in (("LON", linha[2]), ("LAT", linha[3])):
            try:
                d = Decimal(campo)
                if not d.is_finite():
                    raise InvalidOperation
                coords.append(d)
            except InvalidOperation:
                problems.add(f"{pref}: {nome} não numérico", f"linha {ln}: '{campo}'")
                ok = False
        linha_vals = []
        for nome, campo in zip(EXPECTED_HEADER[4:], linha[4:]):
            if INT_RE.match(campo):
                linha_vals.append(int(campo))
            else:
                problems.add(
                    f"{pref}: valor não numérico ou não inteiro (esperado Wh/m²·dia inteiro)",
                    f"linha {ln}, coluna {nome}: '{campo}'",
                )
                ok = False
        if not ok:
            continue
        id_ = int(linha[0])
        if id_ in vistos:
            problems.add(f"{pref}: ID duplicado", f"linha {ln}: ID {id_} (já na linha {vistos[id_]})")
            continue
        vistos[id_] = ln
        ids.append(id_)
        lons.append(coords[0])
        lats.append(coords[1])
        vals.append(linha_vals)

    if n_linhas != exp.n_rows:
        raise HspError(
            f"Arquivo {var.relpath} tem {fmt_int(n_linhas)} linhas; esperado "
            f"{fmt_int(exp.n_rows)}. O download pode estar incompleto."
        )
    return RawTable(var, sha, n_linhas, ids, lons, lats,
                    np.array(vals, dtype=np.int64).reshape(-1, 13))


def _axis(values: list[Decimal], nome: str, exp: Expectations, problems: Problems):
    """Origem, passo e índices de um eixo da grade, em aritmética decimal exata."""
    unicos = sorted(set(values))
    origem = unicos[0]
    dif = [b - a for a, b in zip(unicos, unicos[1:])]
    passo = min(dif) if dif else exp.step
    if passo != exp.step:
        raise HspError(f"Passo da grade em {nome} é {passo}°; esperado {exp.step}°.")
    idx = []
    for v in values:
        q = (v - origem) / passo
        if q != q.to_integral_value():
            problems.add(f"Coordenada fora da grade regular em {nome}",
                         f"{v} não está a um múltiplo inteiro de {passo}° da origem {origem}")
            idx.append(-1)
        else:
            idx.append(int(q))
    return origem, passo, np.array(idx, dtype=np.int64)


def align_and_index(tables: list[RawTable], exp: Expectations) -> tuple[Cells, dict[str, np.ndarray]]:
    """Cruza os 4 arquivos por ID, deriva a grade e ordena por cell_key."""
    problems = Problems()
    ref = tables[0]
    pos_ref = {id_: k for k, id_ in enumerate(ref.ids)}
    ordenados = {ref.var.code: ref.values}
    for t in tables[1:]:
        ids_t = set(t.ids)
        faltam = sorted(set(pos_ref) - ids_t)
        sobram = sorted(ids_t - set(pos_ref))
        for id_ in faltam:
            problems.add(f"IDs de {ref.var.code} ausentes em {t.var.relpath}", f"ID {id_}")
        for id_ in sobram:
            problems.add(f"IDs de {t.var.relpath} ausentes em {ref.var.code}", f"ID {id_}")
        if faltam or sobram:
            continue
        perm = np.empty(len(ref.ids), dtype=np.int64)
        for k, id_ in enumerate(t.ids):
            r = pos_ref[id_]
            perm[r] = k
            if t.lons[k] != ref.lons[r] or t.lats[k] != ref.lats[r]:
                problems.add(
                    "ID com coordenada divergente entre arquivos",
                    f"ID {id_}: {t.var.code} tem LON {t.lons[k]}, LAT {t.lats[k]}; "
                    f"{ref.var.code} tem LON {ref.lons[r]}, LAT {ref.lats[r]}",
                )
        ordenados[t.var.code] = t.values[perm]
    problems.raise_if_any()

    lon0, step, ii = _axis(ref.lons, "LON", exp, problems)
    lat0, _, jj = _axis(ref.lats, "LAT", exp, problems)
    problems.raise_if_any()
    nx, ny = int(ii.max()) + 1, int(jj.max()) + 1
    if ny > 1000:
        raise HspError(f"Grade com {ny} linhas em LAT; a chave i*1000+j exige no máximo 1000.")
    if exp.grid_shape is not None and (nx, ny) != exp.grid_shape:
        raise HspError(
            f"Grade derivada dos dados tem {nx} × {ny} posições (LON × LAT); "
            f"esperado {exp.grid_shape[0]} × {exp.grid_shape[1]}."
        )
    keys = ii * 1000 + jj
    for k in np.flatnonzero(np.bincount(np.unique(keys, return_inverse=True)[1]) > 1):
        problems.add("Duas linhas na mesma célula da grade", f"índice de célula {k}")
    problems.raise_if_any()

    lat = np.array([float(x) for x in ref.lats])
    lon = np.array([float(x) for x in ref.lons])
    n_norte = int((lat > 0).sum())
    if exp.n_north is not None and n_norte != exp.n_north:
        raise HspError(
            f"{fmt_int(n_norte)} células com latitude > 0; esperado {fmt_int(exp.n_north)}."
        )

    ordem = np.argsort(keys, kind="stable")
    cells = Cells(
        atlas_id=np.array(ref.ids, dtype=np.int64)[ordem], i=ii[ordem], j=jj[ordem],
        lat=lat[ordem], lon=lon[ordem], cell_key=keys[ordem],
        lon0=lon0, lat0=lat0, step=step, nx=nx, ny=ny,
    )
    return cells, {code: v[ordem] for code, v in ordenados.items()}


def _metadata(cells: Cells, tables: list[RawTable], n_rows: int) -> dict[str, str]:
    meia = cells.step / 2
    meta = {
        "source": SOURCE_DESCRIPTION,
        "citation_inpe": CITATION_INPE,
        "citation_labren": CITATION_LABREN,
        "license": LICENSE_DATA,
        "imported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "hsp_version": __version__,
        "n_cells": str(len(cells.atlas_id)),
        # Origem e passo derivados dos dados; texto decimal exato, sem float.
        "grid_lon0": str(cells.lon0),
        "grid_lat0": str(cells.lat0),
        "grid_step": str(cells.step),
        "grid_nx": str(cells.nx),
        "grid_ny": str(cells.ny),
        "bbox_west": str(cells.lon0 - meia),
        "bbox_east": str(cells.lon0 + cells.step * (cells.nx - 1) + meia),
        "bbox_south": str(cells.lat0 - meia),
        "bbox_north": str(cells.lat0 + cells.step * (cells.ny - 1) + meia),
    }
    for t in tables:
        meta[f"sha256.{t.var.code}"] = t.sha256
        meta[f"rows.{t.var.code}"] = str(t.n_rows)
    return meta


def write_database(path: Path, cells: Cells, values: dict[str, np.ndarray],
                   tables: list[RawTable]) -> None:
    n = len(cells.atlas_id)
    con = sqlite3.connect(path)
    try:
        con.execute("PRAGMA journal_mode = OFF")
        con.execute("PRAGMA synchronous = OFF")
        con.executescript(SCHEMA)
        con.executemany(
            "INSERT INTO variables VALUES (?, ?, ?, ?, ?)",
            [(v.id, v.code, v.name, v.relpath, "Wh/m2.dia") for v in VARIABLES],
        )
        con.executemany(
            "INSERT INTO cells VALUES (?, ?, ?, ?, ?, ?)",
            zip(cells.cell_key.tolist(), cells.atlas_id.tolist(), cells.i.tolist(),
                cells.j.tolist(), cells.lat.tolist(), cells.lon.tolist()),
        )
        # (N, 4, 13) em ordem de PK (cell_key, variable_id, month).
        arr = np.stack([values[v.code] for v in VARIABLES], axis=1)
        chaves = np.repeat(cells.cell_key, 4 * 13)
        var_ids = np.tile(np.repeat([v.id for v in VARIABLES], 13), n)
        meses = np.tile(np.arange(13), n * 4)
        con.executemany(
            "INSERT INTO irradiation VALUES (?, ?, ?, ?)",
            zip(chaves.tolist(), var_ids.tolist(), meses.tolist(), arr.ravel().tolist()),
        )
        con.executemany("INSERT INTO metadata VALUES (?, ?)",
                        _metadata(cells, tables, tables[0].n_rows).items())
        con.commit()
    finally:
        con.close()


def build_database(data_dir: Path, db_path: Path, exp: Expectations = Expectations(),
                   log=lambda msg: None) -> BuildResult:
    """Valida os CSV e grava o banco de forma atômica (arquivo temporário + rename).

    Não pergunta nada ao usuário: a política de banco existente fica na CLI.
    Qualquer falha deixa `db_path` como estava e remove o temporário.
    """
    if not db_path.parent.is_dir():
        raise HspError(f"A pasta {db_path.parent} do banco não existe.")
    caminhos = check_files(data_dir)

    problems = Problems()
    tables = []
    for var in VARIABLES:
        log(f"Lendo {var.relpath} ...")
        tables.append(read_table(var, caminhos[var.code], exp, problems))
    problems.raise_if_any()
    cells, values = align_and_index(tables, exp)

    log("Calculando relatório de importação ...")
    report = build_report(cells, values, tables)

    fd, tmp = tempfile.mkstemp(prefix=f".{db_path.name}.", suffix=".tmp", dir=db_path.parent)
    os.close(fd)
    tmp_path = Path(tmp)
    try:
        log("Gravando banco ...")
        write_database(tmp_path, cells, values, tables)
        with open(tmp_path, "rb") as f:
            os.fsync(f.fileno())
        # mkstemp cria o arquivo com 0600; o banco final segue a umask do usuário.
        umask = os.umask(0)
        os.umask(umask)
        os.chmod(tmp_path, 0o666 & ~umask)
        os.replace(tmp_path, db_path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
    return BuildResult(db_path, report, len(cells.atlas_id))
