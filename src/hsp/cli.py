"""Interface de linha de comando do `hsp`."""

import argparse
import re
import sys
from pathlib import Path

import json

from hsp import __version__, flags
from hsp.analysis import analyze
from hsp.builddb import build_database
from hsp.citation import citation_text
from hsp.coords import parse_coordinate
from hsp.errors import HspError
from hsp.format import fmt_compact, fmt_int
from hsp.render import build_sizing, lookup_json, lookup_text, size_json, size_text

_TRADUCOES = (
    (r"the following arguments are required: (.*)", r"os seguintes argumentos são obrigatórios: \1"),
    (r"argument (.*?): expected one argument", r"argumento \1: esperado um valor"),
    (r"argument (.*?): expected at least one argument", r"argumento \1: esperado ao menos um valor"),
    (r"argument (.*?): invalid choice: (.*) \(choose from (.*)\)", r"argumento \1: opção inválida: \2 (escolha entre \3)"),
    (r"argument (.*?): invalid choice: (.*)", r"argumento \1: opção inválida: \2"),
    (r"argument (.*?): invalid (\w+) value: (.*)", r"argumento \1: valor inválido para \2: \3"),
    (r"argument (.*?): not allowed with argument (.*)", r"argumento \1: não pode ser usado junto com \2"),
    (r"unrecognized arguments: (.*)", r"argumentos não reconhecidos: \1"),
    (r"^argument (.*?): (.*)", r"argumento \1: \2"),
)


class Parser(argparse.ArgumentParser):
    """ArgumentParser com mensagens e rótulos em português."""

    def format_help(self) -> str:
        return super().format_help().replace("usage:", "uso:").replace("options:", "opções:").replace("positional arguments:", "argumentos posicionais:")

    def format_usage(self) -> str:
        return super().format_usage().replace("usage:", "uso:")

    def error(self, message: str):
        for padrao, troca in _TRADUCOES:
            message = re.sub(padrao, troca, message)
        self.print_usage(sys.stderr)
        self.exit(2, f"{self.prog}: erro: {message}\n")


def _build_parser() -> Parser:
    parser = Parser(
        prog="hsp",
        description="Dimensionamento fotovoltaico com o Atlas Brasileiro de Energia Solar 2017.",
        add_help=False,
    )
    parser.add_argument("-h", "--help", action="help", help="mostra esta ajuda e sai")
    parser.add_argument("--version", action="version", version=f"hsp {__version__}",
                        help="mostra a versão e sai")
    sub = parser.add_subparsers(dest="command", required=True, parser_class=Parser,
                                metavar="comando")

    b = sub.add_parser(
        "importar", add_help=False,
        help="monta o banco SQLite a partir dos CSV do Atlas",
        description="Valida os quatro CSV do Atlas e grava o banco SQLite `hsp.db` na pasta atual.",
    )
    b.add_argument("-h", "--help", action="help", help="mostra esta ajuda e sai")
    b.add_argument("pasta", type=Path, metavar="PASTA",
                   help="pasta com os CSV do Atlas baixados do site (ex.: ./labren_db_brazil_2017)")
    b.add_argument("--forcar", action="store_true",
                   help="sobrescreve o banco existente sem perguntar")
    b.add_argument("-v", "--verboso", action="store_true",
                   help="mostra o andamento, o relatório de importação (avisos incluídos) e a citação")

    def comum(sp, com_json=True):
        sp.add_argument("-h", "--help", action="help", help="mostra esta ajuda e sai")
        sp.add_argument("--lat", required=True, help="latitude em graus decimais, com ponto (ex.: -22.97)")
        sp.add_argument("--lon", required=True, help="longitude em graus decimais, com ponto (ex.: -43.18)")
        sp.add_argument("--albedo", type=flags.albedo, default=0.2,
                        help="albedo do solo, de 0 a 1 (padrão: 0.2)")
        grupo = sp.add_mutually_exclusive_group()
        grupo.add_argument("--inclinacao-graus", type=flags.tilt_deg, nargs="+", metavar="GRAUS",
                           help="inclinações em graus, de 0 a 90 (padrão: 5 10 15 20)")
        grupo.add_argument("--inclinacao-percentual", type=flags.slope_pct, nargs="+", metavar="PCT",
                           help="inclinações como percentual de caimento (≥ 0), convertido com atan(pct/100)")
        sp.add_argument("-v", "--verboso", action="store_true",
                        help="mostra também a irradiação do Atlas, o ajuste do modelo e os valores mensais")
        sp.add_argument("--json", action="store_true", help="saída em JSON (sempre completa)")

    lk = sub.add_parser("consultar", add_help=False, help="mostra a irradiação do Atlas e a HSP nos planos",
                        description="Irradiação do Atlas na coordenada e HSP nos planos, sem dimensionamento.")
    comum(lk)

    sz = sub.add_parser("dimensionar", add_help=False, help="calcula o kWp necessário para uma geração mensal",
                        description="Potência fotovoltaica (kWp) necessária por plano, para uma geração mensal média.")
    comum(sz)
    sz.add_argument("--geracao", type=flags.generation, required=True, metavar="KWH",
                    help="geração mensal média desejada, em kWh/mês (> 0)")
    sz.add_argument("--perda-percentual", type=flags.losses, default=25.0, metavar="PCT",
                    help="perdas do sistema em percentual, de 0 a 50 (25 = 25%%); padrão: 25")
    sz.add_argument("--sombreamento-percentual", type=flags.shading_loss, default=0.0, metavar="PCT",
                    help="perda por sombreamento em percentual, de 0 a 90 (padrão: 0)")
    sz.add_argument("--potencia-modulo", type=flags.module_wp, metavar="WP",
                    help="potência do módulo em Wp, de 50 a 1000 (dá número de módulos e kWp instalado)")
    return parser


def _confirm_overwrite(db: Path) -> bool:
    resposta = input(f"O banco {db} já existe. Sobrescrever? [s/N] ").strip().lower()
    return resposta in ("s", "sim")


def _cmd_build_db(args: argparse.Namespace) -> int:
    db = flags.caminho_banco()
    if db.exists() and not args.forcar:
        if sys.stdin.isatty() and sys.stdout.isatty():
            if not _confirm_overwrite(db):
                print("Importação cancelada; o banco existente foi mantido.")
                return 1
        else:
            raise HspError(
                f"O banco {db} já existe. Use --forcar para sobrescrevê-lo."
            )
    resultado = build_database(args.pasta, db, log=print if args.verboso else (lambda _: None))
    if not args.verboso:
        return 0
    print(f"\nBanco gravado em {db.resolve()} ({fmt_int(resultado.n_cells)} células).\n")
    print(resultado.report.render())
    print(f"\n{citation_text()}")
    return 0


def _analisar(args):
    lat = parse_coordinate(args.lat, "latitude")
    lon = parse_coordinate(args.lon, "longitude")
    return analyze(flags.caminho_banco(), lat, lon, flags.tilt_specs(args.inclinacao_graus, args.inclinacao_percentual), args.albedo)


def _cmd_lookup(args: argparse.Namespace) -> int:
    a = _analisar(args)
    if args.json:
        print(json.dumps(lookup_json(a), ensure_ascii=False, indent=2))
    else:
        print(lookup_text(a, args.verboso))
    return 0


def _cmd_size(args: argparse.Namespace) -> int:
    a = _analisar(args)
    avisos = ([f"perda de {fmt_compact(args.perda_percentual)}% informada; o valor é percentual (25 significa 25%, não 0,25)."]
              if 0 < args.perda_percentual < 1 else [])
    dim = build_sizing(a, args.geracao, args.perda_percentual, args.sombreamento_percentual, args.potencia_modulo)
    if args.json:
        print(json.dumps(size_json(a, args.geracao, dim, args.potencia_modulo, avisos), ensure_ascii=False, indent=2))
    else:
        print(size_text(a, args.geracao, dim, args.potencia_modulo, avisos, args.verboso))
    return 0


def _normalizar_argv(argv: list[str]) -> list[str]:
    """Junta `--lat VALOR` em `--lat=VALOR`, para que o argparse não tome '-22,97' ou
    "-22°58'" por uma opção e o erro seja a mensagem específica de coordenada."""
    saida, k = [], 0
    while k < len(argv):
        if argv[k] in ("--lat", "--lon") and k + 1 < len(argv):
            saida.append(f"{argv[k]}={argv[k + 1]}")
            k += 2
        else:
            saida.append(argv[k])
            k += 1
    return saida


def main(argv: list[str] | None = None) -> int:
    argv = _normalizar_argv(list(sys.argv[1:] if argv is None else argv))
    args = _build_parser().parse_args(argv)
    try:
        if args.command == "importar":
            return _cmd_build_db(args)
        if args.command == "consultar":
            return _cmd_lookup(args)
        if args.command == "dimensionar":
            return _cmd_size(args)
    except HspError as e:
        print(f"erro: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
