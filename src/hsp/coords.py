"""Leitura e validação de coordenadas informadas pelo usuário (docs/banco-e-grade.md#coordenadas-e-célula)."""

import math
import re
from decimal import Decimal

from hsp.errors import HspError
from hsp.format import fmt

# Caixa delimitadora do Atlas (docs/banco-e-grade.md#grade-do-atlas, PDF de metadados): graus decimais.
BOX_WEST, BOX_EAST = Decimal("-73.999"), Decimal("-34.699")
BOX_SOUTH, BOX_NORTH = Decimal("-33.751"), Decimal("5.350")

# Ilhas oceânicas fora da grade do Atlas: (nome, latitude, longitude) aproximadas, só para a
# mensagem de erro ("perto de ...").
ISLANDS = (
    ("Fernando de Noronha", -3.854, -32.424),
    ("Atol das Rocas", -3.856, -33.806),
    ("Ilha da Trindade", -20.510, -29.320),
    ("Arquipélago de São Pedro e São Paulo", 0.917, -29.345),
)
ISLAND_HINT_KM = 300.0  # só decide se a mensagem cita a ilha pelo nome; não escolhe célula

_DECIMAL_RE = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)$")
_COMMA_RE = re.compile(r"^[+-]?\d+,\d*$")
_DMS_RE = re.compile(r"[°º'′\"″]|[A-Za-z]")


def parse_decimal_text(text: str, name: str) -> Decimal:
    """Lê um número em graus decimais com ponto. Rejeita vírgula e graus/minutos/segundos."""
    t = text.strip()
    if _DECIMAL_RE.match(t):
        return Decimal(t)
    if _COMMA_RE.match(t):
        raise HspError(
            f"{name}: '{text}' usa vírgula decimal; use ponto como separador decimal "
            f"(por exemplo, {t.replace(',', '.')})."
        )
    if _DMS_RE.search(t) or len(t.split()) > 1:
        raise HspError(
            f"{name}: '{text}' não é um valor em graus decimais. Informe só graus decimais com "
            "ponto (por exemplo, -22.97); graus, minutos e segundos (22°58'S) não são aceitos. "
            "Para converter, some graus + minutos/60 + segundos/3600 e use sinal negativo para "
            "sul e oeste."
        )
    raise HspError(f"{name}: '{text}' não é um número válido; use graus decimais com ponto, como -22.97.")


def parse_coordinate(text: str, name: str) -> Decimal:
    """Latitude (`name` = 'latitude') ou longitude em graus decimais, dentro do intervalo possível."""
    valor = parse_decimal_text(text, name)
    limite = 90 if name == "latitude" else 180
    if abs(valor) > limite:
        raise HspError(f"{name}: {valor} está fora do intervalo possível (−{limite} a {limite} graus).")
    return valor


def _in_box(lat: Decimal, lon: Decimal) -> bool:
    return BOX_SOUTH <= lat <= BOX_NORTH and BOX_WEST <= lon <= BOX_EAST


def _txt(x: Decimal) -> str:
    return format(x.normalize(), "f")


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def island_hint(lat: float, lon: float) -> str:
    """Frase sobre as ilhas oceânicas, citando a mais próxima quando o ponto está perto dela."""
    nome, dist = min(((n, haversine_km(lat, lon, la, lo)) for n, la, lo in ISLANDS), key=lambda x: x[1])
    lista = ", ".join(n for n, _, _ in ISLANDS)
    if dist <= ISLAND_HINT_KM:
        return (f"O ponto está a cerca de {fmt(dist, 0)} km de {nome}, que não é coberta pelo Atlas. "
                f"O Atlas não cobre as ilhas oceânicas ({lista}).")
    return f"Lembre que o Atlas não cobre as ilhas oceânicas ({lista})."


def check_brazil_box(lat: Decimal, lon: Decimal) -> None:
    """Falha com a correção mais provável quando o ponto cai fora da caixa do Atlas."""
    if _in_box(lat, lon):
        return
    if lon > 0 and _in_box(lat, -lon):
        raise HspError(f"Você quis dizer {_txt(-lon)}? No Brasil a longitude é sempre negativa.")
    if lat > 0 and _in_box(-lat, lon):
        raise HspError(
            f"A latitude {_txt(lat)} fica fora do Brasil. Você quis dizer {_txt(-lat)}? "
            "Inverta o sinal: no hemisfério sul a latitude é negativa."
        )
    if _in_box(-lat, -lon) and lon > 0:
        raise HspError(
            f"O ponto fica fora do Brasil. Você quis dizer latitude {_txt(-lat)} e longitude {_txt(-lon)}? "
            "Inverta os sinais: no Brasil a longitude é sempre negativa."
        )
    if _in_box(lon, lat):
        raise HspError(
            f"Latitude e longitude parecem trocadas. Você quis dizer --lat {_txt(lon)} --lon {_txt(lat)}?"
        )
    raise HspError(
        f"O ponto (latitude {_txt(lat)}, longitude {_txt(lon)}) fica fora da área do Atlas "
        f"(latitude de {fmt(float(BOX_SOUTH), 3)} a {fmt(float(BOX_NORTH), 3)}, longitude de "
        f"{fmt(float(BOX_WEST), 3)} a {fmt(float(BOX_EAST), 3)}). " + island_hint(float(lat), float(lon))
    )
