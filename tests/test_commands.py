"""`hsp consultar` e `hsp dimensionar` de ponta a ponta, sobre um banco sintético (README.md#uso)."""

import json
import re

import pytest

from conftest import make_dataset
from hsp.builddb import build_database
from hsp.cli import main

CITA_INPE = "Atlas Brasileiro de Energia Solar, INPE (Instituto Nacional de Pesquisas Espaciais), 2017."
CITA_LABREN = "LABREN (Laboratório de Modelagem e Estudos de Recursos Renováveis de Energia)"
PONTO = ["--lat", "-0.05", "--lon", "-49.95"]  # dentro da célula (0, 1) do fixture sintético


@pytest.fixture(scope="module")
def banco(tmp_path_factory):
    raiz = tmp_path_factory.mktemp("cmd")
    ds = make_dataset(raiz / "labren_db_brazil_2017")
    db = raiz / "hsp.db"
    build_database(ds.root, db, ds.exp)
    return db


@pytest.fixture(autouse=True)
def _na_pasta_do_banco(banco, monkeypatch):
    monkeypatch.chdir(banco.parent)


def rodar(capsys, *args):
    codigo = main(list(args))
    saida = capsys.readouterr()
    return codigo, saida.out, saida.err


# --- lookup -----------------------------------------------------------------------------------

def test_lookup_texto_padrao_so_hsp_anual_e_citacao_uma_vez(banco, capsys):
    codigo, out, _ = rodar(capsys, "consultar", *PONTO, "--inclinacao-graus", "0", "10")
    assert codigo == 0
    assert "Célula do Atlas usada: ID" in out and "do ponto)" in out
    assert not re.search(r"\b\d\.\d\d\b", out.split("Fonte:")[0])
    assert re.search(r"Norte\s+\d,\d\d", out) and "Laje (0°, orientação irrelevante): " in out
    for oculto in ("GHI (horizontal)", "c_m", "desvio DNI", "Modelo:", "Modelo × Atlas", "Leste e oeste", " jan "):
        assert oculto not in out
    assert out.count("Atlas Brasileiro de Energia Solar") == 1  # só na citação do fim
    assert CITA_INPE in out and CITA_LABREN in out


def test_lookup_verboso_mostra_atlas_modelo_e_meses(banco, capsys):
    codigo, out, _ = rodar(capsys, "consultar", *PONTO, "--inclinacao-graus", "0", "10", "-v")
    assert codigo == 0
    assert re.search(r"GHI \(horizontal\)\s+\d,\d\d", out) and not re.search(r"\b\d\.\d\d\b", out.split("Fonte:")[0])
    assert "Modelo × Atlas no plano da latitude" in out and "c_m" in out and "desvio DNI" in out
    assert " jan " in out and "Leste e oeste, nordeste e noroeste, sudeste e sudoeste têm o mesmo resultado" in out
    for par in ("Leste/Oeste", "Nordeste/Noroeste", "Sudeste/Sudoeste"):
        assert re.search(rf"{par} 10°\s+\d,\d\d", out)
    sem_pares = re.sub(r"(Leste/Oeste|Nordeste/Noroeste|Sudeste/Sudoeste) 10°", "", out)
    assert not re.search(r"^(Oeste|Noroeste|Sudoeste) 10°", sem_pares, re.M)
    assert out.count("Atlas Brasileiro de Energia Solar") == 1


def test_inclinacoes_padrao_e_leste_oeste_juntos(banco, capsys):
    _, out, _ = rodar(capsys, "consultar", *PONTO)
    cab = next(l for l in out.splitlines() if l.startswith("Orientação"))
    assert re.findall(r"\d+° \([\d,]+%\)", cab) == ["5° (8,7%)", "10° (17,6%)", "15° (26,8%)", "20° (36,4%)"]
    assert "Laje" not in out
    nomes = [l.split()[0] for l in out.splitlines() if re.match(r"[A-Z][A-Za-z/]+\s+(?:[★✗] )?\d,\d\d", l)]
    assert nomes == ["Norte", "Nordeste/Noroeste", "Leste/Oeste", "Sudeste/Sudoeste", "Sul"]


def test_lookup_json_com_numeros_nativos_e_citacao(banco, capsys):
    codigo, out, _ = rodar(capsys, "consultar", *PONTO, "--inclinacao-graus", "10", "--json")
    assert codigo == 0
    d = json.loads(out)
    assert isinstance(d["atlas_kwh_per_m2_day"]["GHI"]["annual"], float)
    assert len(d["atlas_kwh_per_m2_day"]["LAT_TILT"]["monthly"]) == 12
    assert len(d["model"]["c_m"]) == 12 and len(d["model"]["dni_deviation_pct"]) == 12
    assert d["planes"][0]["orientation"] == "norte" and len(d["planes"][0]["hsp_monthly"]) == 12
    assert CITA_INPE in d["citation"]["text"] and d["citation"]["labren"].startswith("LABREN")
    assert d["model"]["versions"]["hsp"] and d["model"]["versions"]["pvlib"]
    assert "," not in re.sub(r'"[^"]*"', "", out.replace(", ", " ").replace(",\n", "\n"))  # sem vírgula decimal


def test_banco_inexistente(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    codigo, _, err = rodar(capsys, "consultar", *PONTO)
    assert codigo == 1 and f"Banco não encontrado em {(tmp_path / 'hsp.db').resolve()}. Rode `hsp importar PASTA` primeiro." in err


# --- coordenadas pela CLI ---------------------------------------------------------------------

def test_valor_negativo_via_argparse(banco, capsys):
    codigo, out, _ = rodar(capsys, "consultar", "--lat", "-0.05", "--lon", "-49.95", "--inclinacao-graus", "10")
    assert codigo == 0 and "latitude -0,0500; longitude -49,9500" in out


def test_virgula_decimal_e_graus_minutos_segundos(banco, capsys):
    codigo, _, err = rodar(capsys, "consultar", "--lat", "-22,97", "--lon", "-43.18")
    assert codigo == 1 and "use ponto como separador decimal" in err
    codigo, _, err = rodar(capsys, "consultar", "--lat", "-22°58'S", "--lon", "-43.18")
    assert codigo == 1 and "graus decimais" in err


def test_sugestoes_de_correcao_pela_cli(banco, capsys):
    _, _, err = rodar(capsys, "dimensionar", "--lat", "-22.97", "--lon", "43.18", "--geracao", "450")
    assert "Você quis dizer -43.18? No Brasil a longitude é sempre negativa." in err


def test_ponto_sem_celula_usa_vizinha_e_avisa(banco, capsys):
    # (1, 1) está ausente no fixture: lon -49.9, lat -0.1
    codigo, out, _ = rodar(capsys, "consultar", "--lat", "-0.1", "--lon", "-49.9", "--inclinacao-graus", "10")
    assert codigo == 0 and "Aviso: Ponto fora da área coberta pelo Atlas" in out and "célula vizinha a" in out


def test_ponto_sem_vizinha_falha(banco, capsys):
    codigo, _, err = rodar(capsys, "consultar", "--lat", "-10", "--lon", "-40")
    assert codigo == 1 and "sem células vizinhas" in err and "ilhas oceânicas" in err


# --- flags -------------------------------------------------------------------------------------

def test_tilt_deg_e_slope_pct_sao_mutuamente_exclusivos(banco, capsys):
    with pytest.raises(SystemExit) as e:
        main(["consultar", *PONTO, "--inclinacao-graus", "10", "--inclinacao-percentual", "10"])
    assert e.value.code == 2
    assert "não pode ser usado junto com" in capsys.readouterr().err


@pytest.mark.parametrize("args, trecho", [
    (["--perda-percentual", "60"], "25 significa 25%, não 0,25"),
    (["--perda-percentual", "-5"], "entre 0 e 50"),
    (["--sombreamento-percentual", "95"], "entre 0 e 90"),
    (["--potencia-modulo", "5.8"], "informe em W, não em kW"),
    (["--potencia-modulo", "5800"], "entre 50 e 1000"),
    (["--albedo", "25"], "entre 0 e 1"),
    (["--geracao", "0"], "maior que 0"),
    (["--inclinacao-graus", "91"], "entre 0 e 90"),
    (["--inclinacao-graus", "-5"], "entre 0 e 90"),
    (["--inclinacao-percentual", "-10"], "maior ou igual a 0"),
    (["--perda-percentual", "20,25"], "ponto como separador decimal"),
])
def test_faixas_das_flags(banco, capsys, args, trecho):
    base = ["dimensionar", *PONTO, "--geracao", "450"]
    if args[0] == "--geracao":
        base = [a for a in base if a not in ("--geracao", "450")]
    with pytest.raises(SystemExit) as e:
        main([*base, *args])
    assert e.value.code == 2
    assert trecho in capsys.readouterr().err


def test_limites_das_faixas_sao_aceitos(banco, capsys):
    codigo, _, _ = rodar(capsys, "dimensionar", *PONTO, "--geracao", "450", "--perda-percentual", "50",
                         "--sombreamento-percentual", "90", "--potencia-modulo", "50", "--albedo", "0", "--inclinacao-graus", "0", "90")
    assert codigo == 0
    codigo, _, _ = rodar(capsys, "dimensionar", *PONTO, "--geracao", "450", "--perda-percentual", "0", "--potencia-modulo", "1000",
                         "--albedo", "1", "--inclinacao-graus", "45")
    assert codigo == 0


def test_perda_menor_que_1_gera_aviso_de_percentual(banco, capsys):
    _, out, _ = rodar(capsys, "dimensionar", *PONTO, "--geracao", "450", "--perda-percentual", "0.25",
                      "--inclinacao-graus", "10")
    assert "Aviso: perda de 0,25% informada; o valor é percentual (25 significa 25%, não 0,25)." in out


# --- size ---------------------------------------------------------------------------------------

def test_size_json_confere_com_a_formula_e_tem_tudo_que_a_spec_pede(banco, capsys):
    codigo, out, _ = rodar(capsys, "dimensionar", *PONTO, "--geracao", "450", "--perda-percentual", "20",
                           "--sombreamento-percentual", "10", "--potencia-modulo", "580", "--inclinacao-graus", "0", "10", "--json")
    assert codigo == 0
    d = json.loads(out)
    assert "scenarios" not in d and d["input"]["system_loss_pct"] == 20.0
    assert d["total_loss_pct"] == pytest.approx(28.0) and d["loss_factor"] == pytest.approx(0.72)
    for p in d["planes"]:
        e_ano = sum(h * dias for h, dias in zip(p["hsp_monthly"], (31, 28.25, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)))
        assert p["annual_energy_kwh_per_kwp"] == pytest.approx(e_ano)
        assert p["kwp"] == pytest.approx(450 * 12 / (e_ano * 0.72))
        assert p["modules"] * 0.58 == pytest.approx(p["kwp_installed"])
        assert p["kwp_installed"] >= p["kwp"] - 1e-9
        assert p["estimated_generation_kwh_per_month"] == pytest.approx(p["kwp_installed"] * e_ano * 0.72 / 12)
    assert sum(1 for p in d["planes"] if p["is_best"]) == 1
    melhor = next(p for p in d["planes"] if p["is_best"])
    assert melhor["kwp"] == min(p["kwp"] for p in d["planes"]) and melhor["extra_vs_best_pct"] == 0.0
    assert d["input"]["generation_kwh_per_month"] == 450 and d["input"]["shading_loss_pct"] == 10
    assert d["model"]["parameters"]["albedo"] == 0.2 and d["model"]["parameters"]["transposition"] == "haydavies"
    assert d["reference"]["model_vs_atlas_pct"] == pytest.approx(
        (d["reference"]["model_hsp_annual"] / d["reference"]["atlas_latitude_tilted_annual_kwh"] - 1) * 100)
    assert CITA_INPE in d["citation"]["text"] and "Leste e oeste" in d["footer"]["east_west"]
    assert "perda elétrica bem maior" in d["footer"]["losses"]


def test_laje_uma_vez_em_linha_propria(banco, capsys):
    _, out, _ = rodar(capsys, "dimensionar", *PONTO, "--geracao", "450", "--inclinacao-graus", "0", "10", "20")
    assert out.count("Laje (0°, orientação irrelevante):") == 1
    cabecalho = next(l for l in out.splitlines() if l.startswith("Orientação"))
    assert "10°" in cabecalho and "20°" in cabecalho and " 0°" not in cabecalho
    _, out, _ = rodar(capsys, "dimensionar", *PONTO, "--geracao", "450", "--inclinacao-graus", "10")
    assert "Laje (0°" not in out  # só aparece se 0 estiver na lista


def test_size_texto_cabecalho_tabelas_e_rodape(banco, capsys):
    codigo, out, _ = rodar(capsys, "dimensionar", *PONTO, "--geracao", "450", "--perda-percentual", "25",
                           "--sombreamento-percentual", "10", "--inclinacao-graus", "5", "15")
    assert codigo == 0
    assert "Geração desejada: 450 kWh/mês" in out
    assert "Perdas: 25% do sistema + 10% de sombra = 32,5% no total" in out
    assert "enário" not in out and "\033[" not in out  # sem cenário; sem cor quando a saída não é um terminal
    assert re.search(r"^Norte\s+(★ )?\d,\d\d\s+(★ )?\d,\d\d$", out, re.M)
    faixa = next(l for l in out.splitlines() if l.startswith("📈 Faixa de kWp"))
    assert re.fullmatch(r"📈 Faixa de kWp: ★ mínimo \d,\d\d em Norte \d+°; ✗ máximo \d,\d\d em Sul \d+°", faixa)
    tabela = out.split("Faixa de kWp")[0]
    assert tabela.count("★ ") == 1 and tabela.count("✗ ") == 1  # um melhor e um pior na tabela
    assert "%" not in next(l for l in out.splitlines() if l.startswith("Sul"))
    assert re.search(r"^Leste/Oeste\s+\d,\d\d", out, re.M) and not re.search(r"^(Oeste|Noroeste|Sudoeste)\s", out, re.M)
    assert "O kWp já considera as perdas informadas." in out
    for oculto in ("Modelo × Atlas", "Latitude Tilted", "Modelo:", "têm o mesmo resultado", "HSP média anual"):
        assert oculto not in out
    assert out.count("Atlas Brasileiro de Energia Solar") == 1
    assert CITA_INPE in out and CITA_LABREN in out


def test_size_verboso_acrescenta_modelo_e_nota_leste_oeste(banco, capsys):
    _, out, _ = rodar(capsys, "dimensionar", *PONTO, "--geracao", "450", "--inclinacao-graus", "5", "15", "-v")
    assert "Modelo × Atlas no plano da latitude" in out and "Latitude Tilted" in out and "Modelo: albedo" in out
    assert "têm o mesmo resultado por construção do modelo" in out and "HSP média anual nos planos" in out


def test_dimensionar_cabecalho_mostra_graus_e_percentual(banco, capsys):
    _, out, _ = rodar(capsys, "dimensionar", *PONTO, "--geracao", "450", "--inclinacao-graus", "10", "45", "90")
    cab = next(l for l in out.splitlines() if l.startswith("Orientação"))
    assert "10° (17,6%)" in cab and "45° (100%)" in cab and "90° (vertical)" in cab


def test_slope_pct_mostra_percentual_e_graus_equivalentes(banco, capsys):
    _, out, _ = rodar(capsys, "dimensionar", *PONTO, "--geracao", "450", "--inclinacao-percentual", "10", "100")
    cab = next(l for l in out.splitlines() if l.startswith("Orientação"))
    assert "10% (5,7°)" in cab and "100% (45,0°)" in cab


def test_perda_percentual_aceita_um_valor_so(banco, capsys):
    with pytest.raises(SystemExit) as e:
        main(["dimensionar", *PONTO, "--geracao", "450", "--perda-percentual", "20", "30"])
    assert e.value.code == 2 and "argumentos não reconhecidos: 30" in capsys.readouterr().err


def test_cores_so_em_terminal_ou_com_force_color(banco, capsys, monkeypatch):
    args = ("dimensionar", *PONTO, "--geracao", "450", "--inclinacao-graus", "5", "15")
    monkeypatch.setenv("FORCE_COLOR", "1")
    _, out, _ = rodar(capsys, *args)
    assert "\033[32" in out and "\033[31" in out and "\033[0m" in out and "até +5%" not in out  # sem legenda de cores
    monkeypatch.setenv("NO_COLOR", "1")
    _, out, _ = rodar(capsys, *args)
    assert "\033[" not in out


def test_east_west_praticamente_iguais_no_hemisferio_sul(banco, capsys):
    _, out, _ = rodar(capsys, "dimensionar", *PONTO, "--geracao", "450", "--inclinacao-graus", "20", "--json")
    pl = {p["orientation"]: p for p in json.loads(out)["planes"]}
    assert pl["leste"]["kwp"] == pytest.approx(pl["oeste"]["kwp"], rel=1e-3)


def test_consultar_faixa_de_hsp_depois_da_tabela(banco, capsys):
    _, out, _ = rodar(capsys, "consultar", *PONTO)
    linhas = out.splitlines()
    faixa = next(l for l in linhas if l.startswith("📈 Faixa de HSP anual"))
    valores = [float(x.replace(",", ".")) for l in linhas if re.match(r"[A-Z][A-Za-z/]+\s+(?:[★✗] )?\d,\d\d", l)
               for x in re.findall(r"\d,\d\d", l)]
    assert f"mínimo {str(min(valores)).replace('.', ',')[:4]}" in faixa
    assert f"máximo {str(max(valores)).replace('.', ',')[:4]}" in faixa
    assert linhas.index(faixa) > max(i for i, l in enumerate(linhas) if l.startswith("Sul"))


def test_consultar_marca_melhor_e_pior_hsp(banco, capsys):
    _, out, _ = rodar(capsys, "consultar", *PONTO, "--inclinacao-graus", "10", "20")
    faixa = next(l for l in out.splitlines() if l.startswith("📈 Faixa de HSP anual"))
    assert re.search(r"★ máximo \d,\d\d em \S+ \d+°; ✗ mínimo \d,\d\d em \S+ \d+°", faixa)
    tabela = out.split("Faixa de HSP")[0]
    assert tabela.count("★ ") == 1 and tabela.count("✗ ") == 1
    maximo, minimo = (float(x.replace(",", ".")) for x in re.findall(r"(?:máximo|mínimo) (\d,\d\d)", faixa))
    assert maximo > minimo
    assert "cor:" not in out


def test_consultar_cabecalho_graus_e_percentual(banco, capsys):
    _, out, _ = rodar(capsys, "consultar", *PONTO, "--inclinacao-graus", "10", "45", "90")
    cab = next(l for l in out.splitlines() if l.startswith("Orientação"))
    assert "10° (17,6%)" in cab and "45° (100%)" in cab and "90° (vertical)" in cab
    _, out, _ = rodar(capsys, "consultar", *PONTO, "--inclinacao-percentual", "10", "100")
    cab = next(l for l in out.splitlines() if l.startswith("Orientação"))
    assert "10% (5,7°)" in cab and "100% (45,0°)" in cab
