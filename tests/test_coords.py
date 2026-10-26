"""Coordenadas: leitura, caixa do Brasil e sugestões de correção (docs/banco-e-grade.md#coordenadas-e-célula)."""

from decimal import Decimal

import pytest

from hsp.coords import check_brazil_box, island_hint, parse_coordinate
from hsp.errors import HspError


def test_graus_decimais_com_ponto_e_sinal():
    assert parse_coordinate("-22.97", "latitude") == Decimal("-22.97")
    assert parse_coordinate("+5", "latitude") == Decimal("5")
    assert parse_coordinate("-43.1800", "longitude") == Decimal("-43.18")


@pytest.mark.parametrize("texto", ["-22,97", "43,18", "-22,"])
def test_virgula_decimal_e_rejeitada_com_dica(texto):
    with pytest.raises(HspError, match="use ponto como separador decimal"):
        parse_coordinate(texto, "latitude")


@pytest.mark.parametrize("texto", ["22°58'S", "-22°58'30\"", "22 58 30", "22d58m", "43.18W", "-22º58′"])
def test_graus_minutos_segundos_sao_rejeitados_com_explicacao(texto):
    with pytest.raises(HspError, match="graus decimais"):
        parse_coordinate(texto, "latitude")


@pytest.mark.parametrize("texto", ["abc", "", "1.2.3", "--5", "nan", "inf"])
def test_texto_invalido(texto):
    with pytest.raises(HspError):
        parse_coordinate(texto, "latitude")


def test_intervalo_possivel():
    with pytest.raises(HspError, match="fora do intervalo possível"):
        parse_coordinate("91", "latitude")
    with pytest.raises(HspError, match="fora do intervalo possível"):
        parse_coordinate("-181", "longitude")


def test_ponto_dentro_da_caixa_passa():
    check_brazil_box(Decimal("-22.97"), Decimal("-43.18"))
    check_brazil_box(Decimal("5.35"), Decimal("-34.699"))  # cantos incluídos
    check_brazil_box(Decimal("-33.751"), Decimal("-73.999"))


def test_longitude_positiva_cujo_oposto_cai_na_caixa():
    with pytest.raises(HspError) as e:
        check_brazil_box(Decimal("-22.97"), Decimal("43.18"))
    assert str(e.value) == "Você quis dizer -43.18? No Brasil a longitude é sempre negativa."


def test_latitude_com_sinal_trocado():
    with pytest.raises(HspError) as e:
        check_brazil_box(Decimal("22.97"), Decimal("-43.18"))
    assert "Você quis dizer -22.97" in str(e.value) and "Inverta o sinal" in str(e.value)


def test_latitude_e_longitude_com_os_dois_sinais_trocados():
    with pytest.raises(HspError, match="latitude -22.97 e longitude -43.18"):
        check_brazil_box(Decimal("22.97"), Decimal("43.18"))


def test_latitude_e_longitude_trocadas():
    with pytest.raises(HspError) as e:
        check_brazil_box(Decimal("-43.18"), Decimal("-22.97"))
    assert "parecem trocadas" in str(e.value) and "--lat -22.97 --lon -43.18" in str(e.value)


def test_fora_da_area_sem_correcao_possivel():
    with pytest.raises(HspError, match="fora da área do Atlas"):
        check_brazil_box(Decimal("48.85"), Decimal("2.35"))  # Paris


def test_ilhas_oceanicas_sao_citadas_quando_o_ponto_esta_perto():
    with pytest.raises(HspError) as e:  # Fernando de Noronha: fora da caixa do Atlas
        check_brazil_box(Decimal("-3.85"), Decimal("-32.42"))
    assert "Fernando de Noronha" in str(e.value) and "não cobre as ilhas oceânicas" in str(e.value)
    longe = island_hint(-15.0, -50.0)
    assert "Fernando de Noronha" in longe and "Lembre que o Atlas não cobre" in longe  # lista geral
    assert "a cerca de" not in longe
