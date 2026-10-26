"""Grade: índices, bordas semiabertas, célula ausente e vizinhas (docs/banco-e-grade.md#coordenadas-e-célula)."""

from decimal import Decimal

import pytest

from hsp.coords import haversine_km
from hsp.errors import HspError
from hsp.grid import CellRef, GridMeta, cell_indices, centroid, locate

META = GridMeta(Decimal("-50.0000"), Decimal("-0.2000"), Decimal("0.1000"), 4, 4)


def loja(existentes):
    """Store sintético: (i, j) → CellRef para as posições em `existentes`."""
    def get(i, j):
        if (i, j) not in existentes:
            return None
        lat, lon = centroid(META, i, j)
        return CellRef(i * 1000 + j, 100 * i + j, i, j, float(lat), float(lon))
    return get


def test_ida_e_volta_coordenada_indice_exata():
    for i in range(META.nx):
        for j in range(META.ny):
            lat, lon = centroid(META, i, j)
            assert cell_indices(META, lat, lon) == (i, j)
            # qualquer ponto interno (a menos de meio passo do centroide) volta à mesma célula
            assert cell_indices(META, lat + Decimal("0.0499"), lon - Decimal("0.0499")) == (i, j)
            assert cell_indices(META, lat - Decimal("0.05"), lon - Decimal("0.05")) == (i, j)  # canto inferior pertence


def test_bordas_sao_semiabertas_e_deterministicas():
    lon_borda = META.lon0 + Decimal("0.05")  # divisa entre as colunas 0 e 1
    assert cell_indices(META, Decimal("-0.2"), lon_borda)[0] == 1
    assert cell_indices(META, Decimal("-0.2"), lon_borda - Decimal("0.0000001"))[0] == 0
    lat_borda = META.lat0 + Decimal("0.05")
    assert cell_indices(META, lat_borda, META.lon0)[1] == 1
    assert cell_indices(META, lat_borda - Decimal("0.0000001"), META.lon0)[1] == 0
    # canto: as duas divisas ao mesmo tempo
    assert cell_indices(META, lat_borda, lon_borda) == (1, 1)


def test_celula_existente_e_a_do_poligono_e_nao_a_do_centroide_mais_proximo():
    todas = {(i, j) for i in range(4) for j in range(4)}
    # ponto na borda leste da célula (0, 0): o centroide mais próximo seria o de (0, 0),
    # mas o ponto pertence ao polígono da (1, 0)
    lat, lon = Decimal("-0.2"), META.lon0 + Decimal("0.05")
    loc = locate(META, lat, lon, loja(todas))
    assert (loc.cell.i, loc.cell.j) == (1, 0) and not loc.used_neighbor and loc.warnings == []
    assert loc.distance_km == pytest.approx(haversine_km(float(lat), float(lon), loc.cell.lat, loc.cell.lon))


def test_celula_ausente_usa_a_vizinha_mais_proxima_e_avisa():
    existentes = {(i, j) for i in range(4) for j in range(4)} - {(1, 1)}
    lat, lon = Decimal("-0.0900"), Decimal("-49.9300")  # dentro da (1, 1), perto da (0, 1)
    loc = locate(META, lat, lon, loja(existentes))
    assert loc.used_neighbor and (loc.cell.i, loc.cell.j) == (0, 1)
    esperada = min((haversine_km(float(lat), float(lon), *map(float, centroid(META, i, j))) for i, j in existentes
                    if abs(i - 1) <= 1 and abs(j - 1) <= 1))
    assert loc.distance_km == pytest.approx(esperada)
    assert "Ponto fora da área coberta pelo Atlas (provável oceano, fronteira ou ilha). Usando a célula vizinha a" in loc.warnings[0]
    assert "km." in loc.warnings[0]


def test_vizinha_escolhida_por_distancia_ate_o_centroide_sem_limiar():
    # só a (3, 3) existe; ponto na (1, 1) está a 2 células dela: nenhuma vizinha → falha
    with pytest.raises(HspError, match="sem células vizinhas"):
        locate(META, Decimal("-0.1"), Decimal("-49.9"), loja({(3, 3)}))
    # só a (2, 2) existe: é vizinha diagonal da (1, 1), usada mesmo estando a ~15 km
    loc = locate(META, Decimal("-0.1"), Decimal("-49.9"), loja({(2, 2)}))
    assert (loc.cell.i, loc.cell.j) == (2, 2) and loc.distance_km > 14


def test_ponto_fora_do_indice_da_grade_busca_vizinhas_dentro_dela():
    existentes = {(i, j) for i in range(4) for j in range(4)}
    loc = locate(META, Decimal("-0.2"), Decimal("-50.1"), loja(existentes))  # uma coluna antes da origem
    assert loc.used_neighbor and loc.cell.i == 0


def test_sem_vizinha_longe_de_tudo_cita_as_ilhas():
    with pytest.raises(HspError, match="Atlas não cobre as ilhas oceânicas"):
        locate(META, Decimal("-0.2"), Decimal("-40.0"), loja({(0, 0)}))


def test_meta_a_partir_da_tabela_metadata():
    m = GridMeta.from_metadata({"grid_lon0": "-50.0000", "grid_lat0": "-0.2000", "grid_step": "0.1000",
                                "grid_nx": "4", "grid_ny": "4"})
    assert (m.nx, m.ny, m.step) == (4, 4, Decimal("0.1"))
    assert cell_indices(m, Decimal("-0.2"), Decimal("-50.0")) == (0, 0)
