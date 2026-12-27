# fogo-perto

**Demo:** [fogo-perto.streamlit.app](https://fogo-perto.streamlit.app)

Avisa, em linguagem simples, quando o satélite vê foco de calor dentro ou perto de uma
comunidade da Amazônia: uma terra indígena, uma unidade de conservação, um quilombo ou o ponto
que a própria associação cadastrar.

```
Atenção, Terra Indígena Rio das Garças: 1 ponto de fogo (3 focos de calor) de 8 a 9 km do
território, a leste.
O mais recente foi visto às 16h00 de 12/09.

Foco de calor é o que o satélite vê do alto: pode ser roçado, queimada ou incêndio, e não é
incêndio confirmado.

O que fazer: em caso de incêndio, chame a brigada mais próxima ou ligue 193. Se a fumaça chegar,
fique de preferência em lugar fechado, com portas e janelas fechadas, e beba mais água. Redobre o
cuidado com crianças pequenas, idosos, gestantes e quem tem doença respiratória.

Dados: NASA FIRMS (NOAA-20).
```

(Comunidade e focos fictícios.)

O **código calcula tudo**: quantos focos, a que distância da borda, em que direção, a que horas
e de qual satélite. O **LLM só redige** a primeira frase, e o texto dele só é usado se cada
número, distância, direção, hora e nome bater com os fatos. Se não bater, sai o texto fixo. O
"o que fazer" nunca é escrito pelo modelo.

## Por que existe

Os focos de calor já são públicos: o INPE publica arquivos a cada 10 minutos e a NASA tem uma
API gratuita e até alerta por e-mail. Mas o alerta da NASA é em inglês, exige desenhar a área num
mapa e fala em coordenadas. Quem mora na comunidade quer saber outra coisa: *tem fogo perto da
gente? Onde? É para se preocupar?* O fogo-perto responde isso numa mensagem que dá para mandar
no WhatsApp ou ler no rádio.

## Como funciona

```
focos NASA (VIIRS, MODIS) ─┐                                    ┌─► texto fixo ─────────────┐
                           ├─► junta repetidos ─► mede ─► fatos ┤                           ├─► aviso
focos INPE (GOES, outros) ─┘   (mesmo pixel)      distância     └─► LLM ─► verificador ─────┘   + texto fixo
                                                  e direção              (recusou? fixo)        (o que fazer)
comunidades (Funai, MMA, CSV) ────────────────────┘
```

1. **Focos** ([`fontes.py`](src/fogo_perto/fontes.py)): VIIRS (375 m) e MODIS (1 km) da NASA FIRMS,
   e os arquivos do INPE, que trazem o GOES (pixel de cerca de 2 km, mas uma imagem a cada 10
   minutos). VIIRS de confiança baixa fica de fora.
2. **Repetidos** ([`fatos.py`](src/fogo_perto/fatos.py)): o mesmo lugar visto várias vezes, por um
   ou por vários satélites, conta uma vez. Dois focos são o mesmo lugar quando estão mais perto
   que o pixel do sensor mais grosseiro. Sem isso, um fogo que o GOES vê a cada 10 minutos viraria
   dezenas de "focos".
3. **Pontos de fogo** ([`fatos.py`](src/fogo_perto/fatos.py)): focos vizinhos, a até 1,5 km um do
   outro (2,4 km para o GOES), viram um ponto de fogo. Um incêndio costuma aparecer em vários
   pixels lado a lado do VIIRS, e "28 focos" pode ser só um punhado de fogos. O aviso conta
   pontos de fogo e põe o número de focos entre parênteses, porque os boletins do INPE contam
   focos.
4. **Distância e direção** ([`geo.py`](src/fogo_perto/geo.py)): até a borda do território (ou até o
   ponto), num plano centrado no próprio foco. A direção é a do ponto da borda mais perto até o
   foco: "o fogo está a leste do território". Medir a partir do centro daria erro em terras
   indígenas que passam de 300 km de largura.
5. **Fatos** ([`modelos.py`](src/fogo_perto/modelos.py)): nível (dentro, perto até 5 km, atenção
   até o raio de 10 km, nenhum), pontos de fogo agrupados por direção, com a distância mínima e máxima,
   hora do mais recente no fuso da comunidade, satélites e fontes. A hora é a da última vez que
   qualquer satélite viu o fogo. O fuso vem do estado; em território de mais de um estado, vale o
   primeiro da lista da fonte. Num CSV próprio, use a coluna `uf` ou `fuso`; sem elas, vale a hora
   de Belém.
6. **Texto** ([`texto.py`](src/fogo_perto/texto.py), [`aviso.py`](src/fogo_perto/aviso.py)): o
   texto fixo é montado só com os fatos. Com modelo configurado, o Gemini recebe os fatos em JSON
   e o texto fixo e reescreve a primeira frase. Quando o satélite não viu nada, o modelo nem é
   chamado: é a frase em que um erro ("não há fogo") faria mais mal. Se faltou dado (arquivo do
   INPE ausente ou parado, NASA fora do ar), o aviso diz que não conseguiu consultar, em vez de
   dizer que o satélite não viu foco.
7. **Verificador** ([`verificador.py`](src/fogo_perto/verificador.py)): o texto do modelo é
   recusado se tiver número, distância, direção, hora, data ou nome que não está nos fatos; se
   ligar uma distância à direção errada ("5 km ao norte" quando o grupo do norte está a 2 km);
   se disser que não há fogo, que está seguro ou que o incêndio está confirmado; se der ordem ou
   contato; se usar palavra fora do vocabulário do aviso; se deixar de dizer quantos focos, a que distância e em que direção;
   ou se omitir algum grupo de focos que o texto fixo mostra.
8. **Partes fixas** ([`data/orientacao.yaml`](data/orientacao.yaml)): o aviso de que foco não é
   incêndio confirmado, o "o que fazer" e a fonte dos dados. O "o que fazer" vem do folheto da
   campanha Amazônia sem Incêndios, do Ibama, e das recomendações do Ministério da Saúde para
   queimadas (2ª edição, 2026).

## Fontes de dados

| Dado | Fonte | Acesso | Licença |
|---|---|---|---|
| Focos VIIRS e MODIS | [NASA FIRMS](https://firms.modaps.eosdis.nasa.gov/api/area/csv) | API com chave grátis (e-mail), 5.000 transações a cada 10 min, 1 a 5 dias por chamada, quase tempo real e arquivo histórico | Dados da NASA são de uso livre (CC0, salvo indicação), citando a fonte |
| Focos de todos os satélites, inclusive GOES | [INPE, Programa Queimadas](https://dataserver-coids.inpe.br/queimadas/queimadas/focos/csv/) | CSV sem chave: a cada 10 min (janela de uns dois dias), diário, mensal e anual | Gratuito; a licença não está escrita no site |
| Terras indígenas e aldeias | [Funai, geoprocessamento](https://www.gov.br/funai/pt-br/atuacao/terras-indigenas/geoprocessamento-e-mapas) | GeoServer (WFS), filtro por UF, atualização mensal | Pode ser reproduzido citando a fonte |
| Unidades de conservação | [MMA, CNUC](https://dados.mma.gov.br/dataset/unidadesdeconservacao) | Shapefile (agosto de 2025) | CC BY |
| Cicatrizes de queimada (avaliação) | [MODIS MCD64A1](https://developers.google.com/earth-engine/datasets/catalog/MODIS_061_MCD64A1) (NASA) | Google Earth Engine, script em [`gee/`](gee/cicatrizes_mcd64a1.js) | Sem restrição de uso, citando o DOI 10.5067/MODIS/MCD64A1.061 |

Nenhum dado de comunidade fica no repositório: cada um baixa da fonte oficial. Territórios
quilombolas (IBGE, 2022) e assentamentos (INCRA) entram pelo mesmo leitor de GeoJSON e shapefile,
mas ainda não têm comando de download.

## Avaliação

Tudo abaixo roda com `fogo-perto avaliar`, sem rede e sem chave.

### O cálculo

| Conferência | Resultado |
|---|---|
| 16 cenários fixos com a resposta escrita à mão (nível, pontos de fogo, focos, direção, distância, dentro ou fora) | 62 de 62 conferências certas |
| Distância do `geo.py` contra força bruta (haversine até pontos a cada 50 m da borda), 216 focos sorteados | erro máximo de 0,6 m |

Os cenários cobrem os casos que costumam dar errado: o GOES vendo o mesmo fogo que o VIIRS, o
GOES vendo o mesmo pixel seis vezes, VIIRS de confiança baixa, foco de ontem, foco a 11 km com
raio de 10 km, foco colado na borda, território de 200 km de largura, uma fileira de pixels do
mesmo fogo (um ponto) e dois fogos separados na mesma direção (dois pontos). Os testes cobrem
também território com buraco e hora no fuso do Acre.

### O verificador

Textos bons devem passar; textos errados devem ser recusados. Os errados vêm de duas fontes: 15
escritos à mão e adulterações automáticas de cada texto bom (contagem de focos e de pontos, distância,
direção e hora trocadas, contagem por extenso errada, frase que tranquiliza, que nega o fogo, que confirma
incêndio, que dá ordem, grupo de focos omitido, lugar inventado, contato e distância apagada).

| Conjunto | Textos bons aceitos | Textos errados recusados |
|---|---|---|
| 16 cenários fixos, com paráfrases escritas à mão (usados para ajustar as regras) | 26 de 27 | 312 de 312 |
| 60 cenários sorteados (semente 2026, nunca vistos durante o ajuste) | 52 de 52 | **516 de 522 (98,9%)** |

Os 6 erros que passaram nos sorteados são do mesmo tipo: uma contagem trocada por **outra
contagem que também existe nos fatos**. Por exemplo, "3 pontos de fogo dentro do território"
quando 1 está dentro e 3 estão fora. O verificador liga cada distância à direção mais perto dela, mas ainda não
faz isso com as contagens. É o próximo ajuste.

O texto bom recusado nos fixos é "o foco mais perto está a 2 km": certo, mas sem dizer quantos
pontos de fogo. Recusar é o lado seguro, porque o aviso cai no texto fixo, que diz.

Além dos números, o texto só pode usar um vocabulário fechado. Uma lista de frases proibidas
deixava passar "o fogo já foi apagado" ou "não representa perigo", que não têm número para
conferir. O custo é recusar também textos bons: numa conferência com 10 paráfrases novas, escritas
à mão, 5 foram recusadas por palavras inofensivas ("olá", "pessoal", "muito perto"). Nesses casos
sai o texto fixo. Quanto isso pesa com um modelo de verdade ainda está por medir (abaixo).

Um cuidado: os cenários e os textos foram escritos por mim, junto com as regras. Os números
mostram que as travas pegam os erros que eu soube imaginar, não todos os erros que um modelo pode
cometer.

### O texto do modelo (a medir)

`fogo-perto avaliar --modelo` manda os 64 cenários com foco (12 fixos e 52 sorteados) ao modelo configurado e mede quantos
avisos redigidos passam no verificador, quantos são só uma cópia do texto fixo, por que os outros
são recusados e o tamanho médio. Como
todo aviso recusado vira o texto fixo, isso mede quanto o modelo ajuda, não o risco de mandar
texto errado.

```bash
fogo-perto avaliar --modelo     # precisa de LLM_MODEL e GOOGLE_API_KEY no .env
```

### Com dados reais (a medir)

`fogo-perto avaliar-historico` repete uma temporada passada dia a dia: para cada comunidade e
cada dia, calcula o alerta que teria sido mandado, e compara com as cicatrizes de queimada
mapeadas depois pelo MODIS MCD64A1, que trazem o dia da queima.

- **Precisão:** um alerta está confirmado se algum dos focos que o dispararam caiu numa
  cicatriz com data de 2 dias antes a 10 dias depois.
- **Cobertura:** de todos os dias em que queimou perto da comunidade, em quantos houve alerta
  até 3 dias antes.
- Comparando VIIRS, GOES e os dois juntos, nos raios de 5, 10 e 20 km.

```bash
# 1. Comunidades: terras indígenas do Pará, da Funai
fogo-perto baixar-comunidades --fonte funai --uf PA --saida tis_pa.geojson
# 2. Focos de jun a nov de 2024 no arquivo histórico da NASA (precisa de FIRMS_MAP_KEY)
fogo-perto baixar-focos-historico --inicio 2024-06-01 --fim 2024-11-30 --uf PA \
  --fontes VIIRS_SNPP_SP --saida focos_viirs_2024.csv
#    GOES: baixe os mensais do INPE (focos_mensal_br_2024MM.csv) e converta
fogo-perto converter-inpe --entrada focos_mensal_br_2024*.csv --uf PA --saida focos_inpe_2024.csv
# 3. Cicatrizes: rode gee/cicatrizes_mcd64a1.js no Google Earth Engine e baixe o GeoJSON
# 4. Avaliação
fogo-perto avaliar-historico --comunidades tis_pa.geojson --focos focos_viirs_2024.csv \
  --focos-extra focos_inpe_2024.csv --cicatrizes cicatrizes_mcd64a1_para_2024.geojson \
  --inicio 2024-06-01 --fim 2024-11-30
```

Limites dessa medida: o MCD64A1 tem pixel de 500 m e não vê queimada pequena, então parte dos
"alarmes falsos" pode ser roçado pequeno que queimou de verdade. Nuvem e fumaça escondem focos e
cicatrizes. E foco em pasto que já era pasto também é fogo: a medida diz se queimou, não se
queimou floresta.

## Como rodar

```bash
python -m venv .venv && source .venv/bin/activate   # no Windows: .venv\Scripts\activate
pip install -e ".[dev,demo,gemini]"
cp .env.example .env    # chaves opcionais: GOOGLE_API_KEY e FIRMS_MAP_KEY

fogo-perto exemplo --sem-modelo                      # avisos dos 16 cenários fictícios
fogo-perto avaliar                                   # cálculo e verificador
fogo-perto baixar-comunidades --fonte funai --uf PA --saida tis_pa.geojson
fogo-perto alertar --comunidades tis_pa.geojson --so-com-fogo   # focos de agora (INPE e, com chave, NASA)
pytest -q
```

A associação também pode cadastrar o próprio ponto num CSV com `nome,lat,lon` e passar no
`--comunidades`.

## Demo

`streamlit run streamlit_app.py`. Três modos:

- **Exemplo:** os 16 cenários fictícios, com mapa e o aviso.
- **Agora (Pará):** escolha uma terra indígena da Funai e veja os focos das últimas 24 horas.
- **Repetir uma data:** o aviso que o fogo-perto teria mandado num dia passado, como 12/09/2024,
  no auge da seca. Aparece só com a chave do FIRMS, porque usa o arquivo histórico da NASA. Serve
  também para os meses de chuva no leste da Amazônia, quando o mapa ao vivo fica quase vazio.

No Streamlit Community Cloud: Python 3.12, arquivo `streamlit_app.py`, e os segredos de
[`.streamlit/secrets.toml.example`](.streamlit/secrets.toml.example) em Settings > Secrets. Sem
chave nenhuma, a demo funciona com o texto fixo e os focos do INPE. A demo limita os avisos com
modelo por dia, por visita e por minuto, para caber no plano gratuito.

## Limites

- **Foco de calor não é incêndio.** É um pixel quente: pode ser roçado, queimada controlada,
  incêndio ou outra fonte de calor. O aviso diz isso sempre.
- **O satélite não vê tudo.** Nuvem, fumaça e fogo pequeno ou rasteiro sob a copa escapam, e o
  VIIRS passa poucas vezes por dia. Por isso o aviso nunca diz "não tem fogo", só "o satélite não
  viu foco".
- **Atraso.** Os dados da NASA chegam em geral de 1 a 3 horas depois da passagem do satélite;
  os do INPE, em arquivos a cada 10 minutos. Para quem está vendo a fumaça, o aviso chega tarde.
- **Mandar a mensagem fica para depois.** O MVP gera o aviso; o envio por WhatsApp ou SMS exige
  número e conta comercial, e quem recebe precisa ter pedido.
- **Localização de aldeias.** O fogo-perto só usa o que a Funai já publica, e nada fica no
  repositório.

## Licença

MIT. Dados: NASA FIRMS, INPE, Funai e MMA, nos termos de cada um (tabela acima).
