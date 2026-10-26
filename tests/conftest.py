"""Fixture sintético: células e valores inventados, nunca copiados do Atlas."""

import shutil
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

import pytest

from hsp.atlas import EXPECTED_HEADER, VARIABLES, Expectations

NX, NY = 4, 4
LON0, LAT0 = Decimal("-50.0000"), Decimal("-0.2000")
STEP = Decimal("0.1")
AUSENTES = {(1, 1), (2, 3)}  # posições (i, j) sem célula: a grade é esparsa


def _valores(k: int, codigo: str) -> list[int]:
    ghi = [5000 + 10 * k + 20 * m for m in range(12)]
    dhi = [1500] * 12
    dni = [round((g - d) / 0.6) for g, d in zip(ghi, dhi)]
    tilt = [g + 100 for g in ghi]
    meses = {"GHI": ghi, "DHI": dhi, "DNI": dni, "LAT_TILT": tilt}[codigo]
    return [round(sum(meses) / 12), *meses]


@dataclass
class Dataset:
    root: Path
    rows: dict[str, list[list[str]]]
    exp: Expectations
    header: list[str] = field(default_factory=lambda: list(EXPECTED_HEADER))

    def write(self) -> "Dataset":
        for var in VARIABLES:
            caminho = self.root / var.relpath
            caminho.parent.mkdir(parents=True, exist_ok=True)
            linhas = [";".join(self.header)] + [";".join(r) for r in self.rows[var.code]]
            caminho.write_bytes(("\r\n".join(linhas) + "\r\n").encode("utf-8"))
        return self


def make_dataset(root: Path) -> Dataset:
    posicoes = [(i, j) for i in range(NX) for j in range(NY) if (i, j) not in AUSENTES]
    rows = {v.code: [] for v in VARIABLES}
    for n, (i, j) in enumerate(posicoes, start=1):
        lon = LON0 + i * STEP
        lat = LAT0 + j * STEP
        for v in VARIABLES:
            rows[v.code].append(
                [str(n), "Brazil", f"{lon:.4f}", f"{lat:.4f}", *map(str, _valores(n, v.code))]
            )
    n_norte = sum(1 for _, j in posicoes if LAT0 + j * STEP > 0)
    exp = Expectations(n_rows=len(posicoes), step=STEP, grid_shape=(NX, NY), n_north=n_norte)
    return Dataset(root, rows, exp).write()


@pytest.fixture
def dataset(tmp_path) -> Dataset:
    return make_dataset(tmp_path / "labren_db_brazil_2017")


@pytest.fixture
def db_path(tmp_path) -> Path:
    return tmp_path / "hsp.db"
