"""Formatação de números para o terminal (pt-BR: vírgula decimal, ponto de milhar)."""


def fmt(value: float, decimals: int = 2, signed: bool = False) -> str:
    """Formata `value` em pt-BR. Com `signed`, mostra '+' em valores positivos."""
    texto = f"{value:{'+' if signed else ''},.{decimals}f}"
    return texto.replace(",", "\0").replace(".", ",").replace("\0", ".")


def fmt_int(value: int) -> str:
    return fmt(value, 0)


def fmt_pct(value: float, decimals: int = 1, signed: bool = False) -> str:
    """`value` já em percentual (ex.: 0.8 -> '0,8%')."""
    return fmt(value, decimals, signed) + "%"


def fmt_compact(value: float, max_decimals: int = 2) -> str:
    """Formata sem zeros à direita: 450.0 -> '450'; 32.5 -> '32,5'."""
    texto = fmt(value, max_decimals)
    return texto.rstrip("0").rstrip(",") if "," in texto else texto
