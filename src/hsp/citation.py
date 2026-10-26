"""Citações e licença dos dados do Atlas (exigidas pelo LABREN/INPE)."""

CITATION_INPE = (
    "Atlas Brasileiro de Energia Solar, INPE (Instituto Nacional de Pesquisas "
    "Espaciais), 2017."
)
CITATION_LABREN = (
    "LABREN (Laboratório de Modelagem e Estudos de Recursos Renováveis de "
    "Energia) / CCST (Centro de Ciência do Sistema Terrestre) / INPE "
    "(Instituto Nacional de Pesquisas Espaciais) – Brasil"
)
LICENSE_DATA = "CC BY-NC-ND (INPE/LABREN)"
SOURCE_DESCRIPTION = (
    "Atlas Brasileiro de Energia Solar 2017, 2ª ed.: modelo BRASIL-SR, imagens "
    "de satélite de 1999 a 2015, validado com 503 estações"
)
DOWNLOAD_URL = "https://labren.ccst.inpe.br/atlas_2017-en.html"


def citation_text() -> str:
    """Citação completa, a ser impressa em toda saída derivada dos dados."""
    return f"Fonte: {CITATION_INPE} {CITATION_LABREN}."
