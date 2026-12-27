"""Confere o texto que o modelo escreveu contra os fatos calculados.

O texto só passa se tudo o que ele afirma estiver nos fatos:

1. todo número (em algarismo ou por extenso) existe nos fatos; "N focos" bate com uma contagem,
   "N km" com uma distância ou o raio, e "14h20" com a hora do foco mais recente;
2. toda direção citada (norte, sudeste...) é de um grupo de focos ou de uma parte do território;
3. não há nome próprio que não esteja nos fatos (lugar, rio, órgão inventado);
4. toda palavra é do vocabulário do aviso (VOCABULARIO). Uma lista de frases proibidas nunca fica
   completa: "o fogo já foi apagado" e "não representa perigo" não têm número para conferir;
5. não há frase proibida: "sem fogo", "está seguro", "incêndio confirmado", ordens ("ligue",
   "saia") ou contatos, que ficam no texto fixo;
6. o essencial está lá: quantos focos estão mais perto, a que distância e em que direção (ou
   quantos estão dentro do território);
7. nenhum grupo de focos que o texto fixo mostra ficou de fora: quem mora a oeste precisa saber do
   fogo a oeste, mesmo que haja outro mais perto.

Se qualquer regra falha, o aviso usa o texto fixo. A lista de motivos fica no resultado.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from .geo import DIRECOES
from .modelos import Fatos, Grupo

MAX_CARACTERES = 600
MAX_GRUPOS = 3  # grupos que o texto fixo descreve um a um; o resto entra como "outras direções"

UNIDADES = {
    "zero": 0, "um": 1, "uma": 1, "dois": 2, "duas": 2, "tres": 3, "quatro": 4, "cinco": 5,
    "seis": 6, "sete": 7, "oito": 8, "nove": 9, "dez": 10, "onze": 11, "doze": 12, "treze": 13,
    "catorze": 14, "quatorze": 14, "quinze": 15, "dezesseis": 16, "dezessete": 17, "dezoito": 18,
    "dezenove": 19, "vinte": 20, "trinta": 30, "quarenta": 40, "cinquenta": 50, "sessenta": 60,
    "setenta": 70, "oitenta": 80, "noventa": 90, "cem": 100, "meia": None,
}
DEZENAS = {"vinte", "trinta", "quarenta", "cinquenta", "sessenta", "setenta", "oitenta", "noventa"}
# "um"/"uma" só contam como número quando vêm antes de uma unidade.
ARTIGOS = {"um", "uma"}
UNIDADE_DEPOIS = r"(?:focos?|km|quilometros?|quilometro|pontos?|lugares?|horas?|vezes)"

PROIBIDAS = [
    (r"\bsem (?:fogo|risco|perigo|focos?)\b", "diz que não há fogo ou risco"),
    (r"\bn[aã]o (?:ha|tem|existe|existem) (?:fogo|risco|perigo|incendio|queimada)", "diz que não há fogo ou risco"),
    (r"\bnenhum (?:fogo|risco|perigo|incendio)\b", "diz que não há fogo ou risco"),
    (r"\bseguro|\bsegura\b|\bseguranca garantida|\btranquil|\bpode ficar calm|\bnao se preocup|\bnao precisa se preocupar",
     "tranquiliza sem base"),
    (r"\bconfirmad|\bcom certeza\b|\bcerteza\b|\bcomprovad", "trata foco como incêndio confirmado"),
    (r"\b(?:ligue|liguem|chame|chamem|telefone|disque|saia|saiam|fuja|fujam|evacue|evacuem|corra|corram|"
     r"abandone|abandonem|apague|apaguem|va embora|vao embora)\b", "dá ordem ou orientação (fica no texto fixo)"),
    (r"https?://|www\.|\.com\b|\.br\b|@", "tem link ou contato"),
    (r"\b\d{3,4}\b(?!\s*(?:km|quil))", "tem número que parece telefone ou código"),
]

# Palavras que o modelo pode usar, sem acento. Ficam de fora, de propósito: negação ("não", "sem",
# "nem"), incêndio e queimada (o foco não é confirmado), gravidade, causa, avanço do fogo,
# "longe" (tranquiliza) e palavras de tempo sem hora ("agora", "hoje"). Palavra nova é recusada, e o aviso usa o texto fixo.
VOCABULARIO = set(re.findall(r"[a-z]+", """
a o as os um uma uns umas ao aos e ou de da do das dos em no na nos nas num numa por pelo pela pelos pelas
para com que ele ela eles elas dele dela deles delas este esta estes estas esse essa desse dessa neste nesta
atencao alerta aviso fogo foco focos calor ponto pontos satelite satelites
ver viu viram visto vista vistos vistas detectou detectado detectados registrou registrado registrados
identificou identificado identificados observou observado observados encontrou encontrado encontrados
captou captado captados localizado localizados situado situados indica indicam existe existem
registro registros imagem imagens deteccao dados mostra mostram mostrou aparece aparecem apareceu apareceram ha foi foram esta estao fica ficam sao tem
mais outro outra outros outras tambem total todos cada
km quilometro quilometros distancia hora horas dia
perto proximo proxima proximos proximas ate entre cerca menos colado colada
dentro fora borda limite limites parte partes lado lados direcao direcoes regiao volta redor arredores
territorio terra indigena comunidade aldeia quilombo unidade conservacao area
recente recentes ultimo ultima ultimos ultimas primeiro
"""))

PERMITIDAS_MAIUSCULAS = {
    "atencao", "alerta", "fogo", "aviso", "satelite", "foco", "focos", "o", "a", "os", "as",
}


def normalizar(texto: str) -> str:
    """Minúsculas e sem acento, para comparar palavras."""
    sem_acento = unicodedata.normalize("NFKD", texto)
    sem_acento = "".join(c for c in sem_acento if not unicodedata.combining(c))
    return sem_acento.lower()


@dataclass
class Resultado:
    ok: bool
    motivos: list[str] = field(default_factory=list)


def _numeros_por_extenso(t: str) -> list[tuple[int, int, int]]:
    """Números por extenso em texto normalizado: (valor, início, fim). Junta "vinte e dois"."""
    achados = []
    palavras = list(re.finditer(r"[a-z]+", t))
    i = 0
    while i < len(palavras):
        w = palavras[i].group()
        if w in UNIDADES and UNIDADES[w] is not None:
            valor = UNIDADES[w]
            ini, fim = palavras[i].start(), palavras[i].end()
            if w in DEZENAS and i + 2 < len(palavras) and palavras[i + 1].group() == "e":
                prox = palavras[i + 2].group()
                if prox in UNIDADES and UNIDADES[prox] is not None and UNIDADES[prox] < 10:
                    valor += UNIDADES[prox]
                    fim = palavras[i + 2].end()
                    i += 2
            if w in ARTIGOS:
                depois = t[fim:fim + 20]
                if not re.match(r"\s+" + UNIDADE_DEPOIS + r"\b", depois):
                    i += 1
                    continue
            achados.append((valor, ini, fim))
        i += 1
    return achados


def _numeros(t: str) -> list[tuple[float, int, int, str]]:
    """Todos os números do texto normalizado: (valor, início, fim, o que vem logo depois)."""
    out = []
    for m in re.finditer(r"\d+(?:[.,]\d+)?", t):
        out.append((float(m.group().replace(",", ".")), m.start(), m.end(), t[m.end():m.end() + 14]))
    for valor, ini, fim in _numeros_por_extenso(t):
        out.append((float(valor), ini, fim, t[fim:fim + 14]))
    return out


def _valores_permitidos(f: Fatos) -> dict[str, set[float]]:
    pontos = {f.n_total, f.n_dentro} | {g.n for g in f.grupos} | {sum(g.n for g in f.grupos)}
    focos = {f.n_focos, f.n_focos_dentro} | {g.n_focos for g in f.grupos} | {sum(g.n_focos for g in f.grupos)}
    if len(f.grupos) > 3:
        pontos.add(sum(g.n for g in f.grupos[3:]))
        focos.add(sum(g.n_focos for g in f.grupos[3:]))
    kms = {f.raio_km} | {g.km_min for g in f.grupos} | {g.km_max for g in f.grupos}
    if any(g.menos_de_1km for g in f.grupos):
        kms.add(1)
    horas_txt = set()
    if f.hora:
        h, m = f.hora.split("h")
        horas_txt = {float(h), float(m)}
    data_txt = set()
    if f.data:
        d, mes = f.data.split("/")
        data_txt = {float(d), float(mes)}
    todos = {float(x) for x in pontos | focos | kms} | horas_txt | data_txt | {float(f.janela_h)}
    return {
        "pontos": {float(x) for x in pontos},
        "focos": {float(x) for x in focos},
        "kms": {float(x) for x in kms},
        "hora": horas_txt,
        "todos": todos,
    }


def _nomes_permitidos(f: Fatos) -> set[str]:
    nomes = set(PERMITIDAS_MAIUSCULAS)
    if "nasa" in f.fontes:
        nomes |= {"nasa", "firms"}
    if "inpe" in f.fontes:
        nomes.add("inpe")
    for parte in [f.comunidade, f.tipo, *f.satelites]:
        nomes |= set(re.findall(r"[a-z0-9]+", normalizar(parte)))
    return nomes


def verificar(texto: str, f: Fatos) -> Resultado:
    motivos: list[str] = []
    if not texto or not texto.strip():
        return Resultado(False, ["texto vazio"])
    if len(texto) > MAX_CARACTERES:
        motivos.append(f"texto longo demais ({len(texto)} caracteres)")

    t = normalizar(texto)
    # O nome da comunidade pode ter número ou direção ("Quatro Bocas", "Estrela do Sul"): sai
    # do texto antes das checagens.
    nome = normalizar(f.comunidade)
    sem_tipo = re.sub(r"^(?:terra indigena|aldeia|quilombo|comunidade)\s+", "", nome)
    for variante in sorted({nome, sem_tipo}, key=len, reverse=True):
        t = t.replace(variante, " ")
    # Hora no formato 14h20, 14:20 ou 14h: confere e tira do texto antes da checagem de números.
    permitidos = _valores_permitidos(f)
    for m in re.finditer(r"\b(\d{1,2})\s*(?:h|:)\s*(\d{2})?\b(?!\s*oras)", t):
        h = float(m.group(1))
        mm = float(m.group(2)) if m.group(2) else None
        hora_ok = False
        if f.hora:
            hh, mi = (float(x) for x in f.hora.split("h"))
            hora_ok = h == hh and (mm is None or mm == mi)
        if not hora_ok:
            motivos.append(f"hora que não está nos fatos: {m.group().strip()}")
    t_sem_hora = re.sub(r"\b\d{1,2}\s*(?:h|:)\s*\d{2}\b|\b\d{1,2}h\b", " ", t)
    # Data no formato 23/12: confere e tira.
    for m in re.finditer(r"\b(\d{1,2})/(\d{1,2})\b", t_sem_hora):
        if not f.data or f"{int(m.group(1)):02d}/{int(m.group(2)):02d}" != f.data:
            motivos.append(f"data que não está nos fatos: {m.group()}")
    t_limpo = re.sub(r"\b\d{1,2}/\d{1,2}\b", " ", t_sem_hora)
    # Repetir o aviso fixo ("não é incêndio confirmado") é permitido.
    t_limpo = re.sub(r"\bnao (?:e|sao) (?:um |uma )?(?:incendios? |queimadas? )?confirmad[oa]s?\b", " ", t_limpo)

    t_limpo = re.sub(r"\bpode ser rocado, queimada ou incendio\b", " ", t_limpo)
    if f.nivel == "nenhum":
        t_limpo = re.sub(r"\bnao viu (?:nenhum )?focos?\b", " ", t_limpo)

    for padrao, motivo in PROIBIDAS:
        if re.search(padrao, t_limpo):
            motivos.append(motivo)

    for valor, _ini, _fim, depois in _numeros(t_limpo):
        if re.match(r"\s*focos?\b", depois):
            if valor not in permitidos["focos"]:
                motivos.append(f"contagem que não está nos fatos: {valor:g} focos")
        elif re.match(r"\s*(?:pontos?|lugares?)\b", depois):
            if valor not in permitidos["pontos"]:
                motivos.append(f"contagem que não está nos fatos: {valor:g} pontos")
        elif re.match(r"\s*(?:km|quilometros?)\b", depois):
            if valor not in permitidos["kms"]:
                motivos.append(f"distância que não está nos fatos: {valor:g} km")
        elif re.match(r"\s*horas?\b", depois):
            if valor != f.janela_h:
                motivos.append(f"janela de horas que não está nos fatos: {valor:g} horas")
        elif valor not in permitidos["todos"]:
            motivos.append(f"número que não está nos fatos: {valor:g}")

    direcoes_fatos = {g.direcao for g in f.grupos} | set(f.direcoes_dentro)
    t_dir = t_limpo
    for d in sorted(DIRECOES, key=len, reverse=True):
        padrao = rf"\b{d}\b"
        if re.search(padrao, t_dir):
            if d not in direcoes_fatos:
                motivos.append(f"direção que não está nos fatos: {d}")
            t_dir = re.sub(padrao, " ", t_dir)

    permitidos_nomes = _nomes_permitidos(f)
    for m in re.finditer(r"\b([A-ZÁÉÍÓÚÂÊÔÃÕÇ][\wáéíóúâêôãõç\-]*)", texto.strip()):
        palavra = normalizar(m.group(1))
        inicio_frase = re.search(r"(?:^|[.!?:\n]\s*)$", texto.strip()[: m.start()])
        if inicio_frase:
            continue
        # "Munduruku-Taquara": cada parte do nome composto precisa estar nos fatos.
        if any(p not in permitidos_nomes for p in palavra.split("-") if p):
            motivos.append(f"nome que não está nos fatos: {m.group(1)}")

    conhecidas = VOCABULARIO | permitidos_nomes | set(UNIDADES) | set(DIRECOES)
    estranhas = [p for p in re.findall(r"[a-z]+", t_limpo) if p not in conhecidas]
    motivos += [f"palavra fora do vocabulário do aviso: {p}" for p in estranhas]
    if not f.n_dentro and re.search(r"\bdentro (?:do|da) (?:territorio|terra|comunidade|aldeia|area)\b", t_limpo):
        motivos.append("diz que há foco dentro, e não há")

    motivos += _distancias_com_direcao(t_limpo, f)
    motivos += _menos_de(t_limpo, f)
    motivos += _faltando(t_limpo, f, permitidos)
    motivos += _omitidos(t_limpo, f)
    return Resultado(not motivos, list(dict.fromkeys(motivos)))


KM = r"\s*(?:km|quilometr)"


def _valores_km_pos(frase: str) -> list[tuple[int, int]]:
    """Distâncias citadas numa frase, com a posição: "8 km", "de 8 a 9 km", "entre 8 e 9 km",
    "2 ou 3 km". "1 a 5 km" sem "de", "entre" ou "uns" na frente conta só o 5: é como o texto
    fixo escreve "Mais 1 foco a 5 km". O raio ("a até 10 km") fica de fora."""
    valores = []
    for m in re.finditer(r"\b(\d+)" + KM, frase):
        if re.search(r"\bate\s*$", frase[: m.start()]):
            continue
        valores.append((m.start(), int(m.group(1))))
    for m in re.finditer(r"\b(?:de|entre|uns)\s+(\d+)\s*(?:a|e)\s*\d+" + KM, frase):
        valores.append((m.start(1), int(m.group(1))))
    for m in re.finditer(r"\b(\d+)\s*ou\s*\d+" + KM, frase):
        valores.append((m.start(1), int(m.group(1))))
    return valores


def _valores_km(frase: str) -> list[int]:
    return [v for _p, v in _valores_km_pos(frase)]


def _tem_distancia(t: str, km: int) -> bool:
    return km in _valores_km(t)


def _ligacoes(t: str, f: Fatos) -> list[tuple[int, str]]:
    """Cada distância citada, com a direção de grupo citada mais perto dela na mesma frase
    (em empate, a que vem depois, como em "a 8 km, a leste")."""
    grupos = {g.direcao for g in f.grupos}
    out = []
    for frase in re.split(r"[.;!?]", t):
        dirs = []
        resto = frase
        for d in sorted(DIRECOES, key=len, reverse=True):
            for m in re.finditer(rf"\b{d}\b", resto):
                if d in grupos:
                    dirs.append((m.start(), d))
            resto = re.sub(rf"\b{d}\b", lambda m: " " * len(m.group()), resto)
        if not dirs:
            continue
        for pos, v in _valores_km_pos(frase):
            _dist, _depois, d = min((abs(p - pos), p < pos, d) for p, d in dirs)
            out.append((v, d))
    return out


def _cabe(g: Grupo, v: int) -> bool:
    return g.km_min <= v <= g.km_max or (g.menos_de_1km and v == 1)


def _distancias_com_direcao(t: str, f: Fatos) -> list[str]:
    """Pega "1 foco a 5 km ao norte e 1 a 2 km a leste" quando o grupo do norte está a 2 km e o
    de 5 km é o do leste: os números existem nos fatos, mas estão ligados às direções erradas."""
    grupos = {g.direcao: g for g in f.grupos}
    return [f"distância ligada à direção errada: {v} km" for v, d in _ligacoes(t, f) if not _cabe(grupos[d], v)]


def _omitidos(t: str, f: Fatos) -> list[str]:
    """Grupos (e partes do território) que o texto fixo mostra e o texto do modelo não."""
    ligadas = _ligacoes(t, f)

    def citado(g: Grupo) -> bool:
        return any(d == g.direcao and _cabe(g, v) for v, d in ligadas)

    motivos = [f"omite os pontos de fogo a {g.direcao}" for g in f.grupos[:MAX_GRUPOS] if not citado(g)]
    resto = f.grupos[MAX_GRUPOS:]
    if resto and not re.search(r"\boutras? direc", t) and not all(citado(g) for g in resto):
        motivos.append("omite os pontos de fogo em outras direções")
    motivos += [
        f"omite a parte {d} do território" for d in f.direcoes_dentro if d != "centro" and not re.search(rf"\b{d}\b", t)
    ]
    return motivos


def _menos_de(t: str, f: Fatos) -> list[str]:
    """ "Menos de" só vale para 1 km, e não pode esconder que o grupo vai mais longe: "7 pontos a
    menos de 1 km, a nordeste" é falso se um deles está a 9 km."""
    motivos = [
        f"distância que não está nos fatos: menos de {v} km"
        for v in re.findall(r"\bmenos de (\d+)" + KM, t)
        if v != "1" or not any(g.menos_de_1km for g in f.grupos)
    ]
    for g in f.grupos:
        if g.menos_de_1km and g.n > 1 and g.km_max > 1 and re.search(rf"\b{g.direcao}\b", t) and g.km_max not in _valores_km(t):
            motivos.append(f"não diz até onde vão os pontos de fogo a {g.direcao}")
    return motivos


def _faltando(t: str, f: Fatos, permitidos) -> list[str]:
    """O texto precisa trazer o essencial do alerta."""
    if f.nivel == "nenhum":
        return []
    valores = {v for v, *_ in _numeros(t)}
    faltas = []
    if f.n_dentro:
        if "dentro" not in t:
            faltas.append("não diz que há foco dentro do território")
        if float(f.n_dentro) not in valores and float(f.n_focos_dentro) not in valores:
            faltas.append("não diz quantos pontos de fogo estão dentro")
        return faltas
    g = f.mais_perto
    if float(g.n) not in valores and float(g.n_focos) not in valores:
        faltas.append("não diz quantos pontos de fogo estão mais perto")
    if g.menos_de_1km:
        if "menos de" not in t:
            faltas.append("não diz que o foco está a menos de 1 km")
    elif not any(d == g.direcao and _cabe(g, v) for v, d in _ligacoes(t, f)) and not (
        _tem_distancia(t, g.km_min) and len(f.grupos) == 1
    ):
        faltas.append("não diz a distância do foco mais perto")
    if not re.search(rf"\b{g.direcao}\b", t):
        faltas.append("não diz a direção do foco mais perto")
    return faltas
