"""Texto fixo do aviso, montado só a partir dos fatos, sem modelo."""

from __future__ import annotations

from .geo import DIRECAO_FRASE
from .modelos import Fatos, Grupo
from .verificador import MAX_GRUPOS as MAX_GRUPOS_NO_TEXTO


def _pontos(n: int) -> str:
    return f"{n} ponto de fogo" if n == 1 else f"{n} pontos de fogo"


def _curto(n: int) -> str:
    return f"{n} ponto" if n == 1 else f"{n} pontos"


def _pixels(n_pontos: int, n_focos: int) -> str:
    """"(12 focos de calor)", só quando há mais focos que pontos."""
    if n_focos <= n_pontos:
        return ""
    return f" ({n_focos} focos de calor)"


def _distancia(g: Grupo) -> str:
    if g.menos_de_1km and g.n > 1 and g.km_max > 1:
        return f"de menos de 1 km a {g.km_max} km"
    if g.menos_de_1km:
        return "a menos de 1 km"
    if g.n > 1 and g.km_max != g.km_min:
        return f"de {g.km_min} a {g.km_max} km"
    return f"a {g.km_min} km"


def _referencia(f: Fatos) -> str:
    return "da comunidade" if f.e_ponto else "do território"


def _parte(direcoes: list[str]) -> str:
    if not direcoes or direcoes == ["centro"]:
        return ""
    nomes = [d for d in direcoes if d != "centro"]
    if len(nomes) == 1:
        return f", na parte {nomes[0]}"
    return ", nas partes " + ", ".join(nomes[:-1]) + " e " + nomes[-1]


def _visto(f: Fatos) -> str:
    if not f.hora:
        return ""
    return f" O mais recente foi visto às {f.hora} de {f.data}."


def nucleo(f: Fatos) -> str:
    """A parte do aviso que o modelo pode reescrever: o que o satélite viu, e onde.

    A unidade é o ponto de fogo (focos vizinhos juntos), porque "28 focos" costuma ser poucos
    incêndios vistos em vários pixels. O número de focos aparece entre parênteses na primeira
    frase, para quem conhece os boletins do INPE, que contam focos.
    """
    if f.nivel == "nenhum":
        return (
            f"{f.comunidade}: o satélite não viu foco de calor a até {f.raio_km} km "
            f"{_referencia(f)} nas últimas {f.janela_h} horas."
        )

    if f.nivel == "sem_dados":
        return (
            f"{f.comunidade}: não consegui consultar todos os dados de satélite das últimas {f.janela_h} horas. "
            "Por isso, não dá para dizer se há foco de calor por perto."
        )

    partes: list[str] = []
    if f.n_dentro:
        partes.append(
            f"{f.comunidade}: {_pontos(f.n_dentro)}{_pixels(f.n_dentro, f.n_focos_dentro)} dentro do território"
            f"{_parte(f.direcoes_dentro)}."
        )
        fora = f.grupos[:MAX_GRUPOS_NO_TEXTO]
        for g in fora:
            partes.append(f"Mais {_curto(g.n)} {_distancia(g)} {_referencia(f)}, {DIRECAO_FRASE[g.direcao]}.")
    else:
        g0 = f.grupos[0]
        abertura = "Fogo perto" if f.nivel == "perto" else "Atenção"
        partes.append(
            f"{abertura}, {f.comunidade}: {_pontos(g0.n)}{_pixels(g0.n, g0.n_focos)} {_distancia(g0)} {_referencia(f)}, "
            f"{DIRECAO_FRASE[g0.direcao]}."
        )
        for g in f.grupos[1:MAX_GRUPOS_NO_TEXTO]:
            partes.append(f"Mais {_curto(g.n)} {_distancia(g)}, {DIRECAO_FRASE[g.direcao]}.")
    resto = len(f.grupos) - MAX_GRUPOS_NO_TEXTO
    if resto > 0:
        n_resto = sum(g.n for g in f.grupos[MAX_GRUPOS_NO_TEXTO:])
        partes.append(f"E {_curto(n_resto)} em outras direções, a até {f.raio_km} km.")
    return " ".join(partes) + _visto(f)


AVISO_FOCO = (
    "Foco de calor é o que o satélite vê do alto: pode ser roçado, queimada ou incêndio, "
    "e não é incêndio confirmado."
)
AVISO_SEM_DADOS = "Isto é uma falha na consulta, não um sinal de que está tudo bem. Se você vir fogo, não espere o aviso."
AVISO_PARCIAL = "Parte dos dados de satélite não pôde ser consultada agora: pode haver mais focos do que os deste aviso."
AVISO_NENHUM = "Nuvem e fumaça podem esconder o fogo do satélite. Se você vir fogo, não espere o aviso."
