import sqlite3
import sys
from decimal import Decimal

import pytest

import hsp.builddb as builddb
from hsp.atlas import VARIABLES
from hsp.builddb import build_database
from hsp.cli import main
from hsp.errors import HspError

from conftest import AUSENTES, NX, NY


def _erro(dataset, db_path) -> str:
    with pytest.raises(HspError) as e:
        build_database(dataset.root, db_path, dataset.exp)
    assert not db_path.exists()
    return str(e.value)


def test_importacao_ok(dataset, db_path):
    r = build_database(dataset.root, db_path, dataset.exp)
    n = NX * NY - len(AUSENTES)
    assert r.n_cells == n
    con = sqlite3.connect(db_path)
    assert con.execute("SELECT COUNT(*) FROM cells").fetchone()[0] == n
    assert con.execute("SELECT COUNT(*) FROM irradiation").fetchone()[0] == n * 4 * 13
    meta = dict(con.execute("SELECT key, value FROM metadata"))
    assert meta["grid_lon0"] == "-50.0000" and meta["grid_lat0"] == "-0.2000"
    assert Decimal(meta["grid_step"]) == Decimal("0.1") and meta["n_cells"] == str(n)
    assert meta["bbox_west"] == "-50.0500"
    assert len(meta["sha256.GHI"]) == 64
    assert "Atlas Brasileiro de Energia Solar, INPE" in meta["citation_inpe"]
    # cell_key = i * 1000 + j, e (i, j) recuperáveis das coordenadas
    for key, i, j, lat, lon in con.execute("SELECT cell_key, i, j, lat, lon FROM cells"):
        assert key == i * 1000 + j
        assert lon == pytest.approx(-50.0 + 0.1 * i) and lat == pytest.approx(-0.2 + 0.1 * j)
    # sem temporários sobrando
    assert [p.name for p in db_path.parent.iterdir() if p.suffix == ".tmp"] == []


def test_valor_original_sem_perda_e_view_em_kwh(dataset, db_path):
    build_database(dataset.root, db_path, dataset.exp)
    con = sqlite3.connect(db_path)
    csv_row = dataset.rows["GHI"][0]  # ID 1: ANNUAL e JAN
    wh = con.execute(
        "SELECT value_wh FROM irradiation i JOIN cells c USING (cell_key) "
        "WHERE c.atlas_id = 1 AND variable_id = 1 AND month IN (0, 1) ORDER BY month"
    ).fetchall()
    assert [w[0] for w in wh] == [int(csv_row[4]), int(csv_row[5])]
    kwh = con.execute(
        "SELECT value_kwh FROM irradiation_kwh k JOIN cells c USING (cell_key) "
        "WHERE c.atlas_id = 1 AND variable_id = 1 AND month = 1"
    ).fetchone()[0]
    assert kwh == pytest.approx(int(csv_row[5]) / 1000.0)
    assert kwh < 100  # kWh/m²·dia, não Wh


def test_pasta_ausente(tmp_path, db_path):
    with pytest.raises(HspError) as e:
        build_database(tmp_path / "nada", db_path)
    msg = str(e.value)
    assert "Pasta nada não encontrada em" in msg
    assert "https://labren.ccst.inpe.br/atlas_2017-en.html" in msg
    assert "CSV format – Complete" in msg


def test_csv_ausente(dataset, db_path):
    (dataset.root / "DIFFUSE" / "diffuse_means.csv").unlink()
    msg = _erro(dataset, db_path)
    esperado = dataset.root / "DIFFUSE" / "diffuse_means.csv"
    assert f"Arquivo de Diffuse Irradiation não encontrado em {esperado}." in msg
    assert "seção 'Database download – ENTIRE BRAZIL'" in msg


def test_shapefile_no_lugar_do_csv(dataset, db_path):
    pasta = dataset.root / "DIRECT_NORMAL"
    (pasta / "direct_normal_means.csv").unlink()
    (pasta / "direct_normal_means.shp").write_bytes(b"x")
    msg = _erro(dataset, db_path)
    assert f"Encontrei um shapefile em {pasta}; baixe a versão CSV." in msg


def test_cabecalho_errado(dataset, db_path):
    dataset.header[2] = "LONGITUDE"
    dataset.write()
    msg = _erro(dataset, db_path)
    assert "Esperado: ID;COUNTRY;LON;LAT;ANNUAL;JAN" in msg
    assert "Encontrado: ID;COUNTRY;LONGITUDE;LAT" in msg


def test_arquivo_truncado(dataset, db_path):
    dataset.rows["DHI"].pop()
    dataset.write()
    msg = _erro(dataset, db_path)
    n = dataset.exp.n_rows
    assert f"Arquivo DIFFUSE/diffuse_means.csv tem {n - 1} linhas; esperado {n}." in msg
    assert "O download pode estar incompleto." in msg


def test_id_divergente_entre_arquivos(dataset, db_path):
    dataset.rows["DNI"][2][0] = "999"
    dataset.write()
    msg = _erro(dataset, db_path)
    assert "ID 999" in msg and "ID 3" in msg


def test_coordenada_divergente_entre_arquivos(dataset, db_path):
    dataset.rows["LAT_TILT"][4][3] = "-0.1000" if dataset.rows["LAT_TILT"][4][3] != "-0.1000" else "-0.2000"
    dataset.write()
    msg = _erro(dataset, db_path)
    assert "coordenada divergente" in msg and "ID 5" in msg


def test_valor_nao_numerico(dataset, db_path):
    dataset.rows["GHI"][1][6] = "abc"
    dataset.write()
    msg = _erro(dataset, db_path)
    assert "linha 3, coluna FEB: 'abc'" in msg


def test_valor_vazio_e_nao_inteiro(dataset, db_path):
    dataset.rows["GHI"][0][5] = ""
    dataset.rows["DHI"][0][5] = "1500.5"
    dataset.write()
    msg = _erro(dataset, db_path)
    assert "linha 2, coluna JAN: ''" in msg and "linha 2, coluna JAN: '1500.5'" in msg


def test_id_duplicado(dataset, db_path):
    dataset.rows["GHI"][3][0] = "1"
    dataset.write()
    msg = _erro(dataset, db_path)
    assert "ID duplicado" in msg and "ID 1 (já na linha 2)" in msg


def test_problemas_listam_so_o_limite_e_contam_o_total(dataset, db_path, monkeypatch):
    monkeypatch.setattr(builddb, "MAX_LISTED", 5)
    for r in dataset.rows["GHI"]:
        r[5] = "x"
    dataset.write()
    msg = _erro(dataset, db_path)
    total = dataset.exp.n_rows
    assert f"({total} ocorrência(s))" in msg
    assert msg.count("coluna JAN") == 5 and f"e mais {total - 5}" in msg


def test_coordenada_fora_da_grade(dataset, db_path):
    for v in VARIABLES:
        dataset.rows[v.code][5][2] = "-49.5500"  # a 0,15° da vizinha: não altera o passo
    dataset.write()
    assert "Coordenada fora da grade regular em LON" in _erro(dataset, db_path)


def test_passo_da_grade_diferente_do_esperado(dataset, db_path):
    for v in VARIABLES:
        dataset.rows[v.code][5][2] = "-49.9500"  # cria diferença de 0,05° entre colunas
    dataset.write()
    assert "Passo da grade em LON é 0.0500°; esperado 0.1°." in _erro(dataset, db_path)


def test_celulas_no_hemisferio_norte_diferente_do_esperado(dataset, db_path):
    from dataclasses import replace
    exp = replace(dataset.exp, n_north=dataset.exp.n_north + 1)
    with pytest.raises(HspError, match="células com latitude > 0"):
        build_database(dataset.root, db_path, exp)


def test_falha_no_meio_nao_deixa_banco_nem_temporario(dataset, db_path, monkeypatch):
    def quebra(path, *a, **k):
        sqlite3.connect(path).execute("CREATE TABLE x (a)").connection.commit()
        raise RuntimeError("falha simulada")

    monkeypatch.setattr(builddb, "write_database", quebra)
    with pytest.raises(RuntimeError):
        build_database(dataset.root, db_path, dataset.exp)
    assert list(db_path.parent.glob("*.db")) == [] and list(db_path.parent.glob("*.tmp")) == []


def test_falha_preserva_banco_existente(dataset, db_path, monkeypatch):
    db_path.write_bytes(b"banco antigo")
    monkeypatch.setattr(builddb, "write_database", lambda *a, **k: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        build_database(dataset.root, db_path, dataset.exp)
    assert db_path.read_bytes() == b"banco antigo" and list(db_path.parent.glob("*.tmp")) == []


# --- CLI e política de banco existente ---------------------------------------------------------

@pytest.fixture
def cli(dataset, db_path, monkeypatch):
    monkeypatch.chdir(db_path.parent)
    monkeypatch.setattr("hsp.cli.build_database",
                        lambda d, p, log=None: build_database(d, p, dataset.exp, log or (lambda m: None)))
    return lambda *extra: main(["importar", str(dataset.root), *extra])


def test_cli_sem_verboso_nao_imprime_nada(cli, db_path, capsys):
    assert cli() == 0
    captura = capsys.readouterr()
    assert db_path.exists()
    assert captura.out == "" and captura.err == ""


def test_cli_verboso_imprime_relatorio_e_citacao(cli, db_path, capsys):
    assert cli("--verboso") == 0
    out = capsys.readouterr().out
    assert db_path.exists()
    assert "Relatório de importação" in out
    assert "Atlas Brasileiro de Energia Solar, INPE (Instituto Nacional de Pesquisas Espaciais), 2017." in out
    assert "LABREN (Laboratório de Modelagem" in out
    assert "grade regular de 0,1°" in out  # vírgula decimal pt-BR


def test_banco_existente_sem_force_fora_de_terminal_falha(cli, db_path, capsys, monkeypatch):
    db_path.write_bytes(b"antigo")
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    assert cli() == 1
    assert "já existe. Use --forcar" in capsys.readouterr().err
    assert db_path.read_bytes() == b"antigo"


@pytest.mark.parametrize("resposta, sobrescreve", [("s", True), ("SIM", True), ("n", False), ("", False)])
def test_banco_existente_interativo_pergunta(cli, db_path, monkeypatch, resposta, sobrescreve):
    db_path.write_bytes(b"antigo")
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: resposta)
    assert cli() == (0 if sobrescreve else 1)
    assert (db_path.read_bytes() != b"antigo") == sobrescreve


def test_banco_existente_com_force_sobrescreve(cli, db_path, monkeypatch):
    db_path.write_bytes(b"antigo")
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    assert cli("--forcar") == 0
    assert sqlite3.connect(db_path).execute("SELECT COUNT(*) FROM cells").fetchone()[0] > 0


def test_cli_erro_vai_para_stderr_com_codigo_1(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert main(["importar", str(tmp_path / "nada")]) == 1
    assert "erro: Pasta nada não encontrada" in capsys.readouterr().err


def test_forcar_sem_verboso_sobrescreve_em_silencio(cli, db_path, capsys, monkeypatch):
    db_path.write_bytes(b"antigo")
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    assert cli("--forcar") == 0
    captura = capsys.readouterr()
    assert captura.out == "" and captura.err == ""


def test_v_e_abreviacao_de_verboso(cli, capsys):
    assert cli("-v") == 0
    assert "Relatório de importação" in capsys.readouterr().out
