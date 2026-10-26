"""Regressão do modelo contra a Latitude Tilted com o banco real (pulado se não houver banco).

Roda o protocolo de README.md#validação-contra-o-atlas, com o critério completo (inclusive o de faixa de latitude),
no conjunto de CALIBRAÇÃO (C). Os conjuntos de teste T (consumido) e T2 (consumido) são de uso
único e só rodam por `python -m hsp.validation teste`, nunca aqui.
"""

import os
from pathlib import Path

import numpy as np
import pytest

from hsp import validation as v
from hsp.db import load_all

DB = Path(os.environ.get("HSP_DB", "hsp.db"))
pytestmark = pytest.mark.skipif(not DB.exists(), reason=f"banco real {DB} não encontrado")


@pytest.fixture(scope="module")
def calibracao():
    atlas = load_all(DB)
    c, _ = v.draw_samples(atlas)
    hsp, diag, falhas, _, rows = v.evaluate(DB, atlas, c, {"base": v.Job()}, with_diag=True)
    assert falhas == []
    return atlas, rel_e(atlas, hsp["base"], rows), rows, diag


def rel_e(atlas, hsp, rows):
    return v.rel_errors(hsp, atlas, rows)


def test_criterio_da_secao_11_3_em_c(calibracao):
    atlas, e, rows, _ = calibracao
    aprovado, linhas = v.acceptance(e, atlas.lat[rows])
    assert aprovado, [(l[0], round(l[1] * 100, 2), l[2] * 100) for l in linhas if not l[3]]


def test_modelo_padrao_e_hay_davies():
    from hsp.model.engine import ModelConfig
    assert ModelConfig().transposition == "haydavies"


def test_conservacao_e_ajuste_difuso_em_celulas_reais(calibracao):
    _, _, _, diag = calibracao
    assert np.isfinite(diag["c_m"]).all() and (diag["c_m"] > 0.5).all() and (diag["c_m"] < 1.5).all()


def test_hemisferio_norte_prefere_azimute_180():
    atlas = load_all(DB)
    norte = np.flatnonzero(atlas.lat > 0)[::25]  # amostra de ~200 células
    hsp, _, falhas, _, rows = v.evaluate(DB, atlas, norte, {"n": v.Job(azimuth=0.0), "s": v.Job(azimuth=180.0)})
    assert falhas == []
    mae_n = np.abs(v.rel_errors(hsp["n"], atlas, rows)[:, 1:]).mean()
    mae_s = np.abs(v.rel_errors(hsp["s"], atlas, rows)[:, 1:]).mean()
    assert mae_s < mae_n / 5
