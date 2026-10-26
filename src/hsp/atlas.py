"""Estrutura esperada dos arquivos do Atlas e fatos verificados na importação."""

from dataclasses import dataclass
from decimal import Decimal

MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
EXPECTED_HEADER = ["ID", "COUNTRY", "LON", "LAT", "ANNUAL", *MONTHS]

# Dias de cada mês no ano de referência (2010, não bissexto).
DAYS_IN_MONTH_2010 = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)


@dataclass(frozen=True)
class Variable:
    """Uma das quatro bases do Atlas. A variável é identificada pelo caminho."""

    id: int
    code: str
    name: str
    folder: str
    filename: str

    @property
    def relpath(self) -> str:
        return f"{self.folder}/{self.filename}"


VARIABLES = (
    Variable(1, "GHI", "Global Horizontal Irradiation", "GLOBAL_HORIZONTAL", "global_horizontal_means.csv"),
    Variable(2, "DHI", "Diffuse Irradiation", "DIFFUSE", "diffuse_means.csv"),
    Variable(3, "DNI", "Direct Normal Irradiation", "DIRECT_NORMAL", "direct_normal_means.csv"),
    Variable(4, "LAT_TILT", "Latitude Tilted Irradiation", "TILTED_LATITUDE", "tilted_latitude_means.csv"),
)


@dataclass(frozen=True)
class Expectations:
    """Fatos do Atlas 2017 que o importador re-verifica.

    Os testes substituem estes valores por um fixture sintético pequeno.
    `n_north` e `grid_shape` iguais a None desligam a respectiva verificação.
    """

    n_rows: int = 72272
    step: Decimal = Decimal("0.1")
    grid_shape: tuple[int, int] | None = (393, 391)  # (colunas em LON, linhas em LAT)
    n_north: int | None = 5109  # células com latitude > 0
