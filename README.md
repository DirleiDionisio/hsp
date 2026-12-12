# hsp: dimensionamento fotovoltaico preciso por localização, orientação e inclinação

`hsp` é uma ferramenta de linha de comando para quem dimensiona sistemas fotovoltaicos no Brasil
(projetistas, integradores, engenheiros e curiosos). Dada a geração mensal desejada, ela informa a
potência fotovoltaica (**kWp**) necessária para cada combinação de orientação e inclinação, lado a
lado. O dimensionamento considera, nesta ordem:

1. **as coordenadas GPS**, a variável mais importante: a irradiação solar é calculada para a
   célula do Atlas (cerca de 10 km) que contém o ponto informado;
2. **a orientação e a inclinação reais do telhado**, as duas variáveis que faltam na maioria das
   calculadoras de sistema fotovoltaico.

Para isso, o `hsp` monta um banco SQLite local com a base do **Atlas Brasileiro de Energia Solar
2017** (LABREN/CCST/INPE), calcula a irradiação média diária no plano (**HSP**, em kWh/m²·dia) em
8 orientações e várias inclinações e converte essa HSP em kWp.

Funciona em todo o território coberto pela grade do Atlas (ilhas oceânicas não são cobertas).
Os dados do Atlas **não** acompanham este repositório: você os baixa do site do INPE e o
`hsp importar` monta o banco no seu computador (ver [Licença](#licença-e-citações)).

## Por que o hsp existe

O `hsp` foi criado para atender à demanda da [ZIVOLT Energia Solar](https://zivolt.com.br) por um
dimensionamento **preciso** dos sistemas fotovoltaicos dos seus clientes.

A maioria das calculadoras de sistema fotovoltaico não considera a orientação e a inclinação do
telhado: o dimensionamento corrente toma como referência o plano voltado ao **norte** com a **inclinação
ideal**. Isso vale quando o telhado é assim, mas muitos não são: há águas para leste, oeste ou sul,
e a inclinação vem da estrutura do telhado, não de um ótimo teórico. Ignorar isso subdimensiona o
sistema.

O Atlas só publica a irradiação no plano horizontal e no plano voltado ao norte com inclinação
igual à latitude. O `hsp` reconstrói a irradiação para qualquer orientação e inclinação a partir
dele (ver [Como o modelo funciona](#como-o-modelo-funciona)) e mostra o impacto de cada escolha
no kWp.

**Exemplo** (Rio de Janeiro, 450 kWh/mês, inclinação de 23°, perdas de 25%, o padrão):

```sh
hsp dimensionar --lat -22.97 --lon -43.18 --geracao 450 --inclinacao-graus 23
```

| Orientação | kWp necessário |
|---|---|
| Norte | 3,88 |
| Nordeste/Noroeste | 3,98 |
| Leste/Oeste | 4,29 |
| Sudeste/Sudoeste | 4,71 |
| Sul | 4,94 |

Trecho da saída do `hsp` com os dados do Atlas (fonte na seção [Licença e citações](#licença-e-citações)).
Uma água para leste ou oeste pede cerca de 10% mais potência que o norte, e uma para o sul cerca de
27% a mais. Um sistema dimensionado "para o norte" e instalado numa água leste/oeste ficaria cerca
de 10% abaixo da geração desejada.

## O que o hsp considera

| Variável | Flag | Se não informada |
|---|---|---|
| Localização | `--lat`, `--lon` | obrigatória |
| Geração mensal | `--geracao` | obrigatória |
| **Orientação** | | as 8 são calculadas e mostradas juntas |
| **Inclinação** | `--inclinacao-graus` ou `--inclinacao-percentual` | 5°, 10°, 15° e 20° |
| Perdas do sistema | `--perda-percentual` | 25% |
| Sombreamento | `--sombreamento-percentual` | 0% |
| Albedo do solo | `--albedo` | 0,20 |
| Potência do módulo | `--potencia-modulo` | omitida: sem contagem de módulos |

Só a coordenada e a geração são obrigatórias. Todo o resto assume um valor padrão para simplificar
o uso; informe o valor real quando o conhecer. Os detalhes de cada flag estão em
[`hsp dimensionar`](#hsp-dimensionar).

> **Sobre a precisão.** O ganho do `hsp` é o modelo responder à orientação e à inclinação em vez de
> ignorá-las. A validação contra o Atlas existe só para o plano da latitude (viés anual de +0,49%);
> as demais orientações e inclinações são verificadas por invariantes físicas (ver
> [Validação contra o Atlas](#validação-contra-o-atlas)). O `hsp` não substitui simulação detalhada
> (PVsyst e similares) em projetos grandes.

## Instalação

Requer Python 3.13.

```sh
python3.13 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt   # versões fixadas das dependências
pip install -e .                  # instala o comando `hsp`
hsp --help
```

Para rodar os testes: `pip install -r requirements-dev.txt && pytest`.

## Download dos dados

1. Acesse <https://labren.ccst.inpe.br/atlas_2017-en.html>, seção **"Database download – ENTIRE
   BRAZIL"**, e clique em **"CSV format – Complete"**.
2. Baixe as quatro bases: **"Global Horizontal Irradiation"**, **"Direct Normal Irradiation"**,
   **"Latitude Tilted Irradiation"** e **"Diffuse Irradiation"**.
3. **Atenção:** a janela de shapefile (SHP) tem os mesmos nomes. É preciso usar a de **CSV**.
4. Descompacte tudo numa pasta de sua escolha (aqui, `labren_db_brazil_2017`), com este layout
   interno exato (não há suporte a outra organização nem a arquivos `.zip`):

   ```
   labren_db_brazil_2017/
     GLOBAL_HORIZONTAL/global_horizontal_means.csv
     DIFFUSE/diffuse_means.csv
     DIRECT_NORMAL/direct_normal_means.csv
     TILTED_LATITUDE/tilted_latitude_means.csv
   ```
5. Rode `hsp importar` passando o caminho da pasta do passo 4:

   ```
   hsp importar ./labren_db_brazil_2017
   ```

## Uso

### `hsp importar PASTA`

Valida os quatro CSV da pasta `PASTA` (a pasta descompactada do download, por exemplo `./labren_db_brazil_2017`) e grava o banco `hsp.db` na pasta atual (o nome é fixo; rode `consultar` e `dimensionar` a partir da mesma pasta). Leva cerca de 7 s.

| Flag | Padrão | |
|---|---|---|
| `--forcar` | | sobrescreve o banco existente sem perguntar |
| `-v`, `--verboso` | | mostra o andamento, o relatório de importação e a citação da fonte |

Antes de importar, ele confere cabeçalho, contagem de linhas, valores numéricos, IDs duplicados e
a consistência de ID e coordenada entre os arquivos, e aborta com mensagem específica se algo
estiver errado (nunca descarta linhas em silêncio). A gravação é atômica: uma falha não deixa banco
pela metade. Por padrão só erros são exibidos: numa importação bem-sucedida o comando não imprime nada.
Com `--verboso`, mostra o andamento e, ao final, o relatório de importação com avisos sobre
anomalias físicas nos dados (por exemplo, valores do Atlas em que `(GHI − DHI)/DNI` fica fora de
`(0, 1)`), seguido da citação da fonte.

A grade do Atlas, o schema do banco e as verificações do relatório estão em
[`docs/banco-e-grade.md`](docs/banco-e-grade.md).

### `hsp consultar`

Mostra, para uma coordenada, a HSP média anual de cada plano (orientações nas linhas, inclinações
nas colunas), sem perdas. Os pares espelhados saem juntos, numa linha só ("Leste/Oeste", "Nordeste/Noroeste",
"Sudeste/Sudoeste"), porque o modelo dá o mesmo resultado para os dois lados.

Com `-v` / `--verboso`, mostra também a irradiação do Atlas (GHI, DHI, DNI e Latitude Tilted, anual e
mensal), a HSP mensal de cada plano, a concordância do modelo com o Atlas, o ajuste mensal da
difusa (c_m), o desvio de DNI e a nota sobre os pares espelhados. O `--json` é sempre completo.

```sh
hsp consultar --lat -22.97 --lon -43.18
hsp consultar --lat -22.97 --lon -43.18 --inclinacao-graus 0 10 20 -v
hsp consultar --lat -22.97 --lon -43.18 --json
```

### `hsp dimensionar`

Calcula o kWp necessário por plano, numa tabela só (orientações nas linhas, inclinações nas colunas).

```sh
hsp dimensionar --lat -22.97 --lon -43.18 --geracao 450
hsp dimensionar --lat -22.97 --lon -43.18 --geracao 450 --perda-percentual 20 --sombreamento-percentual 10 --potencia-modulo 580
hsp dimensionar --lat -22.97 --lon -43.18 --geracao 450 --inclinacao-percentual 10 20 30 45
```

| Flag | Padrão | |
|---|---|---|
| `--lat`, `--lon` | obrigatórios | graus decimais **com ponto** (`-22.97`); graus/minutos/segundos e vírgula decimal são rejeitados com mensagem explicativa |
| `--geracao` | obrigatório | geração mensal média desejada, em kWh/mês (> 0) |
| `--perda-percentual` | `25` | perdas do sistema em percentual, um valor, de 0 a 50 (25 = 25%, não 0,25) |
| `--sombreamento-percentual` | `0` | perda por sombreamento em percentual, de 0 a 90 |
| `--inclinacao-graus` | `5 10 15 20` | inclinações em graus, de 0 a 90 |
| `--inclinacao-percentual` | | inclinações como percentual de caimento (≥ 0), convertido com `atan(pct/100)`; exclusivo com `--inclinacao-graus` |
| `--albedo` | `0.2` | albedo do solo, de 0 a 1 |
| `--potencia-modulo` | | potência do módulo, de 50 a 1000 Wp: acrescenta número de módulos, kWp instalado e geração estimada |
| `-v`, `--verboso` | | inclui a HSP anual de cada plano, a irradiação do Atlas, o modelo (parâmetros, concordância com o Atlas, c_m, desvio de DNI) e a nota sobre os pares espelhados |
| `--json` | | mesma informação em JSON, sempre completa: HSPs mensais, c_m, desvio de DNI, parâmetros e versões, com os 8 planos separados |

Orientações (azimute na convenção do pvlib, 0 = norte): norte 0°, nordeste 45°, leste 90°,
sudeste 135°, sul 180°, sudoeste 225°, oeste 270°, noroeste 315°. Inclinação 0 é a laje: a
orientação é irrelevante e a linha aparece uma vez, com a HSP igual à GHI do Atlas.

Saída **ilustrativa** (trecho; **valores sintéticos**, gerados sobre um banco de teste com números
inventados por fórmula, não são do Atlas):

```
$ hsp dimensionar --lat -22.97 --lon -43.18 --geracao 450 --inclinacao-graus 0 10 20 --sombreamento-percentual 10

🌞 Dimensionamento fotovoltaico

📍 Coordenada informada: latitude -22,9700; longitude -43,1800
🧭 Célula do Atlas usada: ID 11, centroide latitude -23,0000; longitude -43,2000 (a 3,9 km do ponto)

⚡ Geração desejada: 450 kWh/mês
📉 Perdas: 25% do sistema + 10% de sombra = 32,5% no total

kWp necessário por orientação e inclinação (menor = melhor)

Orientação ↓  Inclinação →  10° (17,6%)  20° (36,4%)
--------------------------  -----------  -----------
Norte                              4,54       ★ 4,48
Nordeste/Noroeste                  4,60         4,59
Leste/Oeste                        4,76         4,89
Sudeste/Sudoeste                   4,88         5,12
Sul                                5,03       ✗ 5,52
Laje (0°, orientação irrelevante): 4,72

📈 Faixa de kWp: ★ mínimo 4,48 em Norte 20°; ✗ máximo 5,52 em Sul 20°
  ...
Fonte: Atlas Brasileiro de Energia Solar, INPE (...), 2017. LABREN (...) – Brasil.
```

`★` marca o melhor plano e `✗` o pior (menor e maior kWp no `dimensionar`; maior e menor HSP no `consultar`).
Em um terminal, cada kWp é colorido pelo quanto passa do menor (verde até +5%, amarelo até +15%,
vermelho acima); o `consultar` usa o mesmo visual (emojis, cabeçalhos em ciano e a HSP colorida pelo
quanto fica abaixo da maior). Redirecionando a saída para arquivo ou pipe, as cores somem; `NO_COLOR=1` as desliga
e `FORCE_COLOR=1` as mantém (por exemplo, com `| less -R`).

Toda saída de `consultar` e `dimensionar`, no terminal e no JSON, traz a citação da fonte. No terminal os
números usam vírgula decimal (`4,52`); no JSON, números nativos (ponto decimal).

## O que é HSP, perdas e sombreamento

**HSP** (horas de sol pleno) é a irradiação diária no plano dos módulos, em kWh/m²·dia. Como
1 kWp rende, em condições de referência, 1 kW por 1 kW/m² de irradiância, a HSP equivale a
kWh por kWp por dia, **sem perdas**. A energia anual por kWp é a soma mensal da HSP ponderada
pelos dias do mês (fevereiro com 28,25 dias, num ano de 365,25 dias).

O kWp necessário usa a energia **anual**, porque os créditos de energia excedente compensam a
sazonalidade:

```
fator = (1 − perdas/100) × (1 − sombreamento/100)
E_ano = Σ HSP_mês × dias_mês                    # kWh/kWp·ano, sem perdas
kWp   = geração_mensal × 12 / (E_ano × fator)
```

As **perdas do sistema** (cabeamento, inversor, temperatura, sujeira etc.) e a **perda por
sombreamento** se combinam **por multiplicação, nunca por soma**: cada perda age sobre o que sobrou
da anterior. Por isso 25% de sistema + 10% de sombra dão 32,5% de perda total, e não 35%.

A perda por sombreamento representa irradiação bloqueada. Com inversor string, sombra parcial pode
causar perda elétrica bem maior que a proporcional; com microinversores ou otimizadores, a perda
tende a ser próxima da proporcional.

Com `--potencia-modulo`: `n = ceil(kWp × 1000 / Wp)`, `kWp instalado = n × Wp / 1000` e a geração mensal
estimada é `kWp instalado × E_ano × fator / 12`.

## Como o modelo funciona

O Atlas só dá médias mensais do total diário em quatro grandezas: GHI (global horizontal), DHI
(difusa), DNI (direta normal) e a irradiação no plano inclinado na latitude. Para chegar a outros
planos, o `hsp` reconstrói, para cada célula, uma série sintética de 365 dias que reproduz
exatamente as médias do Atlas e a transpõe para cada plano. Ele **não** escala um perfil de céu
claro: isso produziria 30 dias idênticos e levemente nublados, e a transposição é não linear
(transpor o dia médio não dá a média dos dias transpostos).

- **A. Grade temporal.** Ano de referência de 365 dias; dias solares locais (24 h centradas no
  meio-dia solar verdadeiro); passos de 15 min; posição solar pelo SPA (Reda e Andreas, 2004)
  via pvlib.
- **B. Extraterrestre.** Total diário extraterrestre horizontal, com a irradiância extraterrestre de
  Spencer (1971, via pvlib), e índice de claridade mensal K̄T = H_m (GHI do Atlas) ÷ média mensal do
  extraterrestre.
- **C. Distribuição do kt diário.** Distribuição de Bendt, Collares-Pereira e Rabl (1981), com o kt
  máximo de Hollands e Huget (1983, Eq. B3), resolvida para que a média seja exatamente K̄T; 10
  classes equiprováveis, cada uma com a média condicional de kt na sua faixa. O total diário de
  cada dia e classe é reescalado para que a média do mês seja exatamente H_m.
- **D. Perfil intradiário** de Collares-Pereira e Rabl (1979, Eq. 14), normalizado por dia.
- **E. Direta e difusa.** Separação de Erbs, Klein e Duffie (1982) amostra a amostra, com um fator
  mensal c_m que faz a difusa do modelo reproduzir exatamente o DHI do Atlas. c_m longe de 1 indica
  discordância entre a decomposição e o Atlas.
- **F. Diagnóstico com DNI.** O DNI do modelo é comparado ao do Atlas e o desvio é reportado (não é
  restrição).
- **G. Transposição** para o plano pelo modelo de **Hay-Davies** (Hay e Davies, 1980, via pvlib),
  com albedo explícito (padrão 0,20).
- **H. Agregação.** HSP mensal = média dos dias do mês e das classes; HSP anual = média simples dos
  12 meses (mesma convenção do `ANNUAL` do Atlas). A conservação de GHI e DHI (erro relativo
  < 1e-9) é verificada em toda consulta, e o modelo falha se não for atendida.

A laje (inclinação 0) usa a GHI do Atlas por definição. Altitude não entra no cálculo: os totais
diários vêm do Atlas, cujo modelo BRASIL-SR já considera a topografia.

### Validação contra o Atlas

O Atlas só tem referência para **um** plano: voltado ao equador (azimute 0 no hemisfério sul),
com inclinação igual à latitude. O protocolo compara o modelo com essa Latitude Tilted:

- amostras estratificadas por faixa de latitude (4°) e longitude (3 faixas), semente fixa, só
  células com latitude ≤ 0: **C** (300 células, calibração) e conjuntos de teste de 2.000 células,
  disjuntos entre si;
- erro relativo `e = (modelo − Atlas)/Atlas`; métricas de viés, MAE, P95 e máximo no anual e em cada
  mês; critério de aceite: |viés| anual ≤ 2%, MAE anual ≤ 3%, P95 anual ≤ 5%, MAE mensal ≤ 5%, P95
  mensal ≤ 10% e |viés anual| ≤ 3% em cada faixa de latitude;
- toda escolha de parâmetro é feita só em C; os conjuntos de teste rodam **uma única vez**.

As demais orientações e inclinações não têm referência no Atlas e são verificadas por invariantes,
testadas automaticamente:

- conservação de G e DHI' (erro relativo < 1e-9);
- inclinação 0 = GHI do Atlas;
- Perez com inclinação 0 contra a GHI: desvio < 0,2%;
- simetria leste/oeste: diferença < 0,1%;
- ordem física para células com latitude < −10°: norte > leste/oeste > sul no anual, e sul
  decrescente com a inclinação.

Resultados agregados:

| Modelo de transposição | Conjunto de teste | Viés anual | MAE anual | P95 anual | Critério |
|---|---|---|---|---|---|
| Perez | T (2.000 células) | +1,14% | 1,14% | 2,51% | reprovado em uma faixa* |
| **Hay-Davies** | T2 (2.000 células) | **+0,49%** | **0,49%** | **0,96%** | **aprovado** |

\* O Perez reprovou só o viés anual da faixa de 36°S a 32°S (+3,42%, com 6 células; limite 3%),
efeito sistemático: o erro do Perez contra o Atlas cresce cerca de 0,10 ponto percentual por grau
de inclinação, contra 0,03 no Hay-Davies. O modelo de transposição do Atlas dá menos ganho que o
Perez em inclinações altas. O padrão passou a Hay-Davies; o conjunto T foi declarado consumido e
T2 (disjunto de C e T) foi rodado uma vez. No Hay-Davies, MAE mensal máximo de 1,64% e viés anual
por faixa de latitude entre +0,11% e +1,26%.

Outros resultados da validação:

- **Sensibilidades (em C):** N = 5, 10 e 20 classes dão o mesmo resultado; passo de 5 min e
  decomposição `erbs_driesse` não mudam nada; albedo de 0,15 a 0,25 muda o viés anual em ±0,08
  ponto. A escolha do modelo de transposição é a que mais pesa (viés anual em C: Hay-Davies
  +0,50%, Perez +1,15%, isotrópico +0,01%, este com erro mensal sazonal de −2% a +2,5%).
- **Hemisfério norte:** nas células com latitude > 0, o Atlas usou o plano voltado ao sul
  (azimute 180). O modelo com azimute 180 fica a no máximo 0,27% por mês; com azimute 0, a até
  2,4%, com padrão sazonal. Por isso a concordância do `hsp` usa azimute 180 quando a latitude é
  positiva.
- **Rio de Janeiro:** viés anual de cerca de +0,7% no estado e +0,9% no município do Rio, estável
  (desvio-padrão de 0,05%).

Para reproduzir a validação (resultados em `reports/`, ignorada pelo git):
`python -m hsp.validation calibracao`, `... tempo`, `... relatorio`. Os conjuntos de teste, uma
vez consumidos, só rodam de novo com `--allow-rerun`.

## Limitações

- **Grade de cerca de 10 km** (células de 0,1° × 0,1°): a coordenada é associada à célula do
  polígono que a contém.
- **Médias climatológicas de 1999–2015**, derivadas de imagens de satélite; sem tendências
  recentes nem variabilidade interanual.
- **Incerteza do próprio Atlas:** REQM de 395 a 467 Wh/m²·dia na GHI mensal (cerca de 8–10%).
- **Série sintética** derivada de médias mensais; a variabilidade dentro do dia (nuvens passageiras)
  não é representada.
- **Simetria leste/oeste:** os dados são médias diárias e o perfil intradiário é simétrico em
  torno do meio-dia solar. O modelo não representa tardes mais nubladas que manhãs, comum em várias
  regiões do Brasil. Por construção, leste = oeste, nordeste = noroeste e sudeste = sudoeste (as
  diferenças que aparecem nas tabelas, de até 0,1%, vêm de assimetrias numéricas do SPA).
- **Validação só no plano da latitude:** as demais orientações e inclinações dependem da física do
  modelo e são verificadas só por invariantes (conservação, simetria, ordem física).
- **Albedo constante** em todo o Brasil (padrão 0,20, configurável).
- **Sombreamento** só como percentual informado pelo usuário.
- **Ilhas oceânicas não cobertas:** Fernando de Noronha, Atol das Rocas, Ilha da Trindade e
  Arquipélago de São Pedro e São Paulo.
- **K̄T acima de 0,7:** a distribuição foi validada pelos autores para K̄T de 0,3 a 0,7; uma fração
  muito pequena dos valores do Atlas (jul e ago) passa um pouco disso.
- **DNI do Atlas** tem valores fisicamente inconsistentes em algumas células (o relatório de
  importação os lista); o desvio de DNI do modelo é só diagnóstico.
- **Não substitui simulação detalhada** (PVsyst e similares) em projetos grandes.

## Desempenho

Medido numa máquina Apple M1 Pro, macOS, Python 3.13.3:

| | Tempo |
|---|---|
| Dados da célula no banco (chave primária em `cells` + faixa em `irradiation`, conexão aberta) | 0,04 ms (mediana; meta: < 5 ms) |
| `hsp consultar` ou `hsp dimensionar` completos, 32 planos (padrão) + referência (inclui iniciar o Python) | ≈ 1,4 s (meta: ≤ 10 s) |
| `hsp importar` | ≈ 7 s (banco de 66 MB) |

## Licença e citações

- **Código:** [MIT](LICENSE).
- **Dados:** o Atlas Brasileiro de Energia Solar é distribuído pelo INPE/LABREN sob **CC BY-NC-ND**.
  O site do LABREN diz que a base "não pode ser reproduzida, copiada integral ou parcialmente para
  propósitos comerciais sem a expressa autorização do INPE"; o uso como insumo de análises é livre,
  com citação da fonte. **O uso comercial dos dados depende de autorização do INPE**, o que é
  relevante para integradores. Este repositório não distribui os dados, nem o banco gerado, nem
  relatórios derivados deles (exceto os poucos valores do exemplo da introdução, com a fonte
  citada); o `.gitignore` os exclui, e você não deve redistribuí-los.
- **Citações obrigatórias.** Ao usar resultados do `hsp`, cite:
  - "Atlas Brasileiro de Energia Solar, INPE (Instituto Nacional de Pesquisas Espaciais), 2017."
  - LABREN (Laboratório de Modelagem e Estudos de Recursos Renováveis de Energia) / CCST (Centro de
    Ciência do Sistema Terrestre) / INPE (Instituto Nacional de Pesquisas Espaciais) – Brasil.

  Subprodutos gerados com os dados (tabelas, gráficos etc.) devem indicar o uso da base; por isso
  toda saída do `consultar` e do `dimensionar` já traz essa citação.

Referências dos métodos:

- Bendt, P.; Collares-Pereira, M.; Rabl, A. (1981). The frequency distribution of daily insolation
  values. *Solar Energy* 27(1), 1-5.
- Hollands, K. G. T.; Huget, R. G. (1983). A probability density function for the clearness index,
  with applications. *Solar Energy* 30(3), 195-209.
- Collares-Pereira, M.; Rabl, A. (1979). The average distribution of solar radiation: correlations
  between diffuse and hemispherical and between daily and hourly insolation values. *Solar Energy*
  22(2), 155-164.
- Erbs, D. G.; Klein, S. A.; Duffie, J. A. (1982). Estimation of the diffuse radiation fraction for
  hourly, daily and monthly-average global radiation. *Solar Energy* 28(4), 293-302.
- Hay, J. E.; Davies, J. A. (1980). Calculations of the solar radiation incident on an inclined
  surface. *Proc. First Canadian Solar Radiation Data Workshop*, 59.
- Spencer, J. W. (1971). Fourier series representation of the position of the sun. *Search* 2(5),
  172.
- Reda, I.; Andreas, A. (2004). Solar position algorithm for solar radiation applications. *Solar
  Energy* 76(5), 577-589.
- Anderson, K. S. et al. (2023). pvlib python: 2023 project update. *Journal of Open Source
  Software* 8(92), 5994.
