# Banco de dados, grade do Atlas e relatório de importação

Detalhes de implementação que o [README](../README.md) não repete: a geometria da grade, como uma
coordenada vira uma célula, o schema do banco e as verificações do `hsp importar`.

## Grade do Atlas

Os quatro CSV (GHI, DHI, DNI e Latitude Tilted) têm cabeçalho idêntico e 72.272 linhas cada:

```
ID;COUNTRY;LON;LAT;ANNUAL;JAN;FEB;MAR;APR;MAY;JUN;JUL;AUG;SEP;OCT;NOV;DEC
```

Separador `;`, decimal `.`, fim de linha CRLF, UTF-8. Como cabeçalho e contagem são iguais nos
quatro, a variável é identificada pelo caminho do arquivo, não pelo conteúdo. O mesmo `ID` tem as
mesmas `LON`/`LAT` nos quatro arquivos, então o join é por `ID`.

- **Unidade:** valores inteiros em Wh/m²·dia, média mensal do total diário. `ANNUAL` é a média
  simples dos 12 meses (diferença máxima de 1,08 Wh, arredondamento), não ponderada por dias.
- **Grade regular de 0,1°, esparsa:** só há células do território (72.272 das 393 × 391 posições da
  caixa). `LON`/`LAT` são o centroide de um polígono de 0,1° × 0,1° (PDF de metadados). Os
  centroides seguem `LON = −73,949 + i·0,1` (i = 0..392) e `LAT = −33,7005 + j·0,1` (j = 0..390);
  os deslocamentos são diferentes em cada eixo. O `hsp importar` deriva origem e passo dos dados e
  os grava em `metadata`, em vez de fixá-los no código.
- **Caixa delimitadora** (PDF de metadados): oeste 73,999° W, leste 34,699° W, norte 5,350° N, sul
  33,751° S. Datum SIRGAS 2000, compatível com WGS84/GPS na escala de metros.
- **Ilhas oceânicas fora da grade:** Fernando de Noronha, Atol das Rocas, Ilha da Trindade e
  Arquipélago de São Pedro e São Paulo.
- **Hemisfério norte:** 5.109 células têm latitude > 0.
- **Modelo do plano inclinado não informado:** nem o PDF de metadados, nem o livro do Atlas (2ª ed.,
  2017), nem o site do LABREN dizem qual modelo de transposição gerou a Latitude Tilted. Só dizem
  "plano inclinado na latitude do local". Por isso o `hsp` mede a concordância contra ela, mas não
  a trata como verdade (ver [Validação](../README.md#validação-contra-o-atlas)).

## Coordenadas e célula

**Entrada.** Só graus decimais (`--lat`, `--lon`). Graus/minutos/segundos são rejeitados com
mensagem explicativa. Vírgula decimal (`-22,97`) também, com a dica "use ponto como separador
decimal".

**Caixa do Brasil.** Fora da caixa acima, o `hsp` sugere a correção mais provável:

- longitude positiva cujo oposto cai na caixa: "Você quis dizer -43.18? No Brasil a longitude é
  sempre negativa.";
- latitude fora da caixa cujo oposto cai nela: sugere inverter o sinal;
- latitude e longitude trocadas que cabem na caixa: sugere a troca.

**Célula.** É a do polígono que contém o ponto, não a de centroide mais próximo:

```
i = floor((lon − lon0 + 0,05) / 0,1)
j = floor((lat − lat0 + 0,05) / 0,1)
```

com `lon0`/`lat0` lidos da tabela `metadata`. As bordas são semiabertas, para o resultado ser
determinístico (um ponto exatamente na borda pertence sempre à mesma célula).

**Célula ausente** (ponto no oceano, fora da fronteira ou entre células não cobertas): usa-se a
célula existente mais próxima entre as 8 vizinhas (distância haversine até o centroide), com o
aviso "Ponto fora da área coberta pelo Atlas (provável oceano, fronteira ou ilha). Usando a célula
vizinha a X km." Sem vizinha existente, o comando falha e cita as ilhas oceânicas quando o ponto
está perto delas. Não há limiar fixo de distância: a geometria da grade decide.

A saída mostra sempre o centroide usado e a distância do ponto até ele.

## Banco de dados

Modelagem normalizada, em `hsp.db`:

| Objeto | Conteúdo |
|---|---|
| `cells` | `cell_key INTEGER PRIMARY KEY` (`i * 1000 + j`), `atlas_id INTEGER UNIQUE`, `i`, `j`, `lat`, `lon` (centroides) |
| `variables` | `id`, `code` (`GHI`, `DHI`, `DNI`, `LAT_TILT`), nome e arquivo de origem |
| `irradiation` | `cell_key`, `variable_id`, `month` (0 = anual, 1–12), `value_wh INTEGER`; PK `(cell_key, variable_id, month)`, `WITHOUT ROWID` |
| `irradiation_kwh` (view) | `value_wh / 1000.0`, em kWh/m²·dia |
| `metadata` | chave/valor: fonte, as duas citações e a licença; data da importação e SHA-256 de cada CSV; origem, passo e caixa da grade; contagens de linhas e versão do `hsp` |

`irradiation` guarda o valor original do CSV, sem perda, para poder ser auditado. A conversão
Wh → kWh existe em um único lugar: a view.

Uma consulta típica faz um lookup por chave primária em `cells` e uma leitura por faixa de PK em
`irradiation` (meta: menos de 5 ms; ver [Desempenho](../README.md#desempenho)).

## Relatório de importação

Falhas estruturais abortam a importação (pasta ou CSV ausente, shapefile no lugar do CSV, cabeçalho
ou contagem de linhas diferentes, valor não numérico, ID duplicado, ID/coordenada divergente entre
arquivos). Anomalias físicas geram **aviso**, com a contagem e até 20 células de exemplo:

- valores nulos, não numéricos ou ≤ 0;
- GHI mensal comparado à irradiação extraterrestre horizontal média do mês na célula: avisa se o
  índice de claridade K̄T for ≥ 0,85;
- DHI < GHI em todas as células e meses;
- cosseno zenital médio implícito `(GHI − DHI) / DNI` dentro de (0, 1) em todas as células e meses
  (detecta colunas trocadas e unidades erradas);
- `ANNUAL` contra a média simples dos meses: diferença ≤ 1,5 Wh;
- distribuição (percentis) da razão Latitude Tilted / GHI anual, para inspeção.

O relatório sai com `hsp importar --verboso`. Nunca se descartam linhas em silêncio.
