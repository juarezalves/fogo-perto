"""Texto fixo do aviso, montado só a partir dos fatos, sem modelo."""

from __future__ import annotations

from .geo import DIRECAO_FRASE
from .modelos import Fatos, Grupo

MAX_GRUPOS_NO_TEXTO = 3


def _focos(n: int) -> str:
    return f"{n} foco de calor" if n == 1 else f"{n} focos de calor"


def _curto(n: int) -> str:
    return f"{n} foco" if n == 1 else f"{n} focos"


def _distancia(g: Grupo) -> str:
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
    """A parte do aviso que o modelo pode reescrever: o que o satélite viu, e onde."""
    if f.nivel == "nenhum":
        return (
            f"{f.comunidade}: o satélite não viu foco de calor a até {f.raio_km} km "
            f"{_referencia(f)} nas últimas {f.janela_h} horas."
        )

    partes: list[str] = []
    if f.n_dentro:
        partes.append(f"{f.comunidade}: {_focos(f.n_dentro)} dentro do território{_parte(f.direcoes_dentro)}.")
        fora = f.grupos[:MAX_GRUPOS_NO_TEXTO]
        for g in fora:
            partes.append(f"Mais {_curto(g.n)} {_distancia(g)} {_referencia(f)}, {DIRECAO_FRASE[g.direcao]}.")
    else:
        g0 = f.grupos[0]
        abertura = "Fogo perto" if f.nivel == "perto" else "Atenção"
        partes.append(
            f"{abertura}, {f.comunidade}: {_focos(g0.n)} {_distancia(g0)} {_referencia(f)}, "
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
AVISO_NENHUM = "Nuvem e fumaça podem esconder o fogo do satélite. Se você vir fogo, não espere o aviso."
