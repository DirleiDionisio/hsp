"""Análise de uma coordenada: célula do Atlas, modelo e HSP nos planos (usada por lookup e size)."""

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import numpy as np
import pvlib

from hsp import __version__
from hsp.coords import check_brazil_box
from hsp.db import DbStore, connect, read_cell_values, read_metadata
from hsp.grid import GridMeta, Location, locate
from hsp.model.engine import CellInputs, CellModel, ModelConfig, build_cell_model
from hsp.planes import ORIENTATIONS


@dataclass
class PlaneResult:
    orientation: str | None  # None na laje
    azimuth: float | None
    tilt_deg: float
    slope_pct: float | None  # caimento informado pelo usuário, se foi dado
    hsp_monthly: np.ndarray  # (12,) kWh/m²·dia

    @property
    def hsp_annual(self) -> float:
        """Média simples dos 12 meses (mesma convenção do ANNUAL do Atlas)."""
        return float(np.mean(self.hsp_monthly))


@dataclass
class CellAnalysis:
    lat_in: Decimal
    lon_in: Decimal
    location: Location
    atlas: np.ndarray  # (4, 13) Wh/m²·dia: GHI, DHI, DNI, LAT_TILT × (anual, jan..dez)
    model: CellModel
    albedo: float
    laje: PlaneResult | None
    planes: list[PlaneResult]  # inclinações > 0, por inclinação e depois orientação
    reference: PlaneResult  # plano da latitude (inclinação |lat|)
    reference_azimuth: float
    agreement_pct: float  # modelo × Atlas no plano da latitude, anual
    meta: dict[str, str]

    def versions(self) -> dict[str, str]:
        return {"hsp": __version__, "pvlib": pvlib.__version__}

    def model_parameters(self) -> dict:
        c = self.model.cfg
        return {"albedo": self.albedo, "transposition": c.transposition, "decomposition": c.decomposition,
                "n_classes": c.n_classes, "time_step_min": c.dt_min, "reference_year": 2010,
                "extraterrestrial": "Spencer, solar constant 1366.1 W/m2"}


def analyze(db: Path, lat: Decimal, lon: Decimal, tilts: list[tuple[float, float | None]],
            albedo: float) -> CellAnalysis:
    """Valida o ponto, localiza a célula, roda o modelo e calcula todos os planos pedidos.

    `tilts` é uma lista de (inclinação em graus, caimento % informado ou None). Inclinação 0 é a
    laje: a orientação não importa, calcula-se uma vez (HSP = GHI do Atlas).
    """
    check_brazil_box(lat, lon)
    con = connect(db)
    try:
        meta = read_metadata(con)
        loc = locate(GridMeta.from_metadata(meta), lat, lon, DbStore(con))
        values = read_cell_values(con, loc.cell.cell_key)
    finally:
        con.close()

    inp = CellInputs(loc.cell.lat, loc.cell.lon, values[0, 1:].astype(float),
                     values[1, 1:].astype(float), values[2, 1:].astype(float))
    model = build_cell_model(inp, ModelConfig(albedo=albedo))

    laje, planos = None, []
    for tilt, slope in tilts:
        if tilt == 0.0:
            laje = PlaneResult(None, None, 0.0, slope, model.hsp(0.0, 0.0))
            continue
        for nome, az in ORIENTATIONS.items():
            planos.append(PlaneResult(nome, az, tilt, slope, model.hsp(tilt, az)))
    # O Atlas usa o plano voltado ao equador: norte (0°) no hemisfério sul, sul (180°) no norte
    # (verificado na validação do gate 3 com as células de latitude > 0).
    az_ref = 0.0 if loc.cell.lat <= 0 else 180.0
    ref = PlaneResult(None, az_ref, abs(loc.cell.lat), None, model.hsp(abs(loc.cell.lat), az_ref))
    atlas_anual = values[3, 0] / 1000.0
    return CellAnalysis(lat, lon, loc, values, model, albedo, laje, planos, ref, az_ref,
                        (ref.hsp_annual / atlas_anual - 1.0) * 100.0, meta)
