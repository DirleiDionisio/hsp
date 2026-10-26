"""Localização do ponto na grade do Atlas (docs/banco-e-grade.md#coordenadas-e-célula): célula do polígono que contém o ponto."""

from dataclasses import dataclass
from decimal import ROUND_FLOOR, Decimal
from typing import Callable

from hsp.coords import haversine_km, island_hint
from hsp.errors import HspError
from hsp.format import fmt


@dataclass(frozen=True)
class GridMeta:
    """Origem (centroide da célula 0,0), passo e dimensões, lidos da tabela `metadata`."""

    lon0: Decimal
    lat0: Decimal
    step: Decimal
    nx: int
    ny: int

    @classmethod
    def from_metadata(cls, meta: dict[str, str]) -> "GridMeta":
        return cls(Decimal(meta["grid_lon0"]), Decimal(meta["grid_lat0"]), Decimal(meta["grid_step"]),
                   int(meta["grid_nx"]), int(meta["grid_ny"]))


@dataclass(frozen=True)
class CellRef:
    cell_key: int
    atlas_id: int
    i: int
    j: int
    lat: float  # centroide
    lon: float


@dataclass
class Location:
    cell: CellRef
    distance_km: float  # do ponto informado até o centroide usado
    used_neighbor: bool
    warnings: list[str]


def cell_indices(meta: GridMeta, lat: Decimal, lon: Decimal) -> tuple[int, int]:
    """Índices (i, j) do polígono que contém o ponto, em aritmética decimal exata.

    i = floor((lon − lon0 + passo/2)/passo), j = floor((lat − lat0 + passo/2)/passo).
    Bordas semiabertas: o ponto exatamente na divisa vai para a célula de índice maior.
    """
    meio = meta.step / 2
    i = ((lon - meta.lon0 + meio) / meta.step).to_integral_value(rounding=ROUND_FLOOR)
    j = ((lat - meta.lat0 + meio) / meta.step).to_integral_value(rounding=ROUND_FLOOR)
    return int(i), int(j)


def centroid(meta: GridMeta, i: int, j: int) -> tuple[Decimal, Decimal]:
    """(lat, lon) do centroide da célula (i, j)."""
    return meta.lat0 + j * meta.step, meta.lon0 + i * meta.step


CellStore = Callable[[int, int], CellRef | None]


def locate(meta: GridMeta, lat: Decimal, lon: Decimal, store: CellStore) -> Location:
    """Célula que contém o ponto; se não existir, a existente mais próxima entre as 8 vizinhas.

    A vizinha é escolhida pela distância haversine do ponto ao centroide. Não há limiar fixo
    de distância: a geometria da grade decide. Sem vizinha existente, falha.
    """
    i, j = cell_indices(meta, lat, lon)
    flat, flon = float(lat), float(lon)
    cell = store(i, j) if 0 <= i < meta.nx and 0 <= j < meta.ny else None
    if cell is not None:
        return Location(cell, haversine_km(flat, flon, cell.lat, cell.lon), False, [])

    candidatas = []
    for di in (-1, 0, 1):
        for dj in (-1, 0, 1):
            if (di, dj) == (0, 0) or not (0 <= i + di < meta.nx and 0 <= j + dj < meta.ny):
                continue
            viz = store(i + di, j + dj)
            if viz is not None:
                candidatas.append((haversine_km(flat, flon, viz.lat, viz.lon), viz))
    if not candidatas:
        raise HspError(
            "Ponto fora da área coberta pelo Atlas e sem células vizinhas. " + island_hint(flat, flon)
        )
    dist, viz = min(candidatas, key=lambda x: x[0])
    aviso = (f"Ponto fora da área coberta pelo Atlas (provável oceano, fronteira ou ilha). "
             f"Usando a célula vizinha a {fmt(dist, 1)} km.")
    return Location(viz, dist, True, [aviso])
