"""Cruza focos de calor com uma comunidade e calcula os fatos do alerta.

Tudo o que o aviso pode dizer sai daqui: quantos focos, a que distância, em que direção, a que
horas e de quais satélites. O modelo de linguagem nunca calcula nada disso.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from . import geo
from .modelos import ORDEM_FAMILIA, RESOLUCAO_KM, Comunidade, Fatos, Foco, Grupo

NOME_SATELITE = {
    "N": "Suomi NPP",
    "NPP": "Suomi NPP",
    "NPP-375": "Suomi NPP",
    "NPP-375D": "Suomi NPP",
    "N20": "NOAA-20",
    "NOAA-20": "NOAA-20",
    "N21": "NOAA-21",
    "NOAA-21": "NOAA-21",
    "A": "Aqua",
    "AQUA": "Aqua",
    "AQUA_M-T": "Aqua",
    "AQUA_M-M": "Aqua",
    "T": "Terra",
    "TERRA": "Terra",
    "TERRA_M-T": "Terra",
    "TERRA_M-M": "Terra",
}


def nome_satelite(sat: str) -> str:
    s = sat.strip().upper()
    if s in NOME_SATELITE:
        return NOME_SATELITE[s]
    if s.startswith("GOES"):
        return s.replace("GOES", "GOES", 1)
    return sat.strip()


def juntar_repetidos(focos: Iterable[Foco], janela_h: float = 48.0) -> list[tuple[Foco, int]]:
    """Junta o mesmo ponto visto mais de uma vez, por um ou por vários satélites.

    Dois focos são o mesmo lugar quando estão mais perto que o pixel do sensor mais grosseiro dos
    dois (VIIRS 375 m, MODIS 1 km, GOES 2 km) e foram vistos dentro da janela. Fica o foco do
    sensor mais fino e, entre esses, o mais recente; o número devolvido diz quantas vezes o lugar
    foi visto. Sem isso, um fogo que o GOES vê a cada 10 minutos viraria dezenas de "focos".
    """
    ordenados = sorted(focos, key=lambda f: (ORDEM_FAMILIA[f.familia], -f.quando.timestamp()))
    mantidos: list[list] = []  # [foco, vezes]
    for f in ordenados:
        for item in mantidos:
            k = item[0]
            tol = max(RESOLUCAO_KM[f.familia], RESOLUCAO_KM[k.familia])
            perto = geo.distancia_pontos_km(f.lat, f.lon, k.lat, k.lon) <= tol
            if perto and abs((f.quando - k.quando).total_seconds()) <= janela_h * 3600:
                item[1] += 1
                break
        else:
            mantidos.append([f, 1])
    return [(f, n) for f, n in mantidos]


def _km_inteiro(d: float) -> tuple[int, bool]:
    """Distância arredondada para o aviso. Abaixo de 1 km vira "menos de 1 km"."""
    if d < 1.0:
        return 1, True
    return int(round(d)), False


def calcular(
    comunidade: Comunidade,
    focos: Iterable[Foco],
    *,
    agora: datetime | None = None,
    raio_km: int = 10,
    janela_h: int = 24,
    perto_km: int = 5,
    familias: tuple[str, ...] = ("viirs", "modis", "goes"),
    viirs_baixa: bool = False,
) -> Fatos:
    """Fatos do alerta para uma comunidade.

    - janela: só entram focos vistos nas últimas `janela_h` horas antes de `agora`;
    - raio: só entram focos a até `raio_km` km da borda (ou do ponto);
    - VIIRS de confiança baixa fica de fora, a não ser que `viirs_baixa` seja verdadeiro;
    - nível: "dentro" se há foco dentro do território, "perto" se o mais perto está a até
      `perto_km`, "atencao" se está a até `raio_km`, e "nenhum" se o satélite não viu nada.
    """
    agora = agora or datetime.now(UTC)
    inicio = agora - timedelta(hours=janela_h)
    oeste, sul, leste, norte = geo.caixa_com_folga(comunidade.geometria, raio_km + 1)

    candidatos = [
        f
        for f in focos
        if f.familia in familias
        and inicio <= f.quando <= agora
        and oeste <= f.lon <= leste
        and sul <= f.lat <= norte
        and (viirs_baixa or not (f.familia == "viirs" and f.confianca == "baixa"))
    ]

    medidos: list[tuple[Foco, float, str]] = []
    for f, _vezes in juntar_repetidos(candidatos, janela_h):
        d, rumo = geo.medir(comunidade.geometria, f.lat, f.lon)
        if d <= raio_km:
            medidos.append((f, d, rumo))

    dentro = [(f, rumo) for f, d, rumo in medidos if d == 0.0]
    fora = [(f, d, rumo) for f, d, rumo in medidos if d > 0.0]

    por_direcao: dict[str, list[float]] = defaultdict(list)
    for _f, d, rumo in fora:
        por_direcao[rumo].append(d)
    grupos = []
    for rumo, ds in por_direcao.items():
        km_min, menos = _km_inteiro(min(ds))
        km_max, _ = _km_inteiro(max(ds))
        grupos.append(Grupo(rumo, len(ds), km_min, km_max, menos))
    grupos.sort(key=lambda g: (g.menos_de_1km is False, g.km_min, -g.n, geo.DIRECOES.index(g.direcao)))

    direcoes_dentro = sorted({r for _f, r in dentro}, key=lambda r: (r == "centro", geo.DIRECOES.index(r) if r in geo.DIRECOES else 9))

    if dentro:
        nivel = "dentro"
    elif grupos and grupos[0].km_min <= perto_km:
        nivel = "perto"
    elif grupos:
        nivel = "atencao"
    else:
        nivel = "nenhum"

    hora = data = None
    if medidos:
        ultimo = max(f.quando for f, _d, _r in medidos).astimezone(ZoneInfo(comunidade.fuso))
        hora = f"{ultimo.hour}h{ultimo.minute:02d}"
        data = f"{ultimo.day:02d}/{ultimo.month:02d}"

    satelites = sorted({nome_satelite(f.satelite) for f, _d, _r in medidos})
    fontes = sorted({f.fonte for f, _d, _r in medidos})
    return Fatos(
        comunidade=comunidade.nome,
        tipo=comunidade.tipo,
        e_ponto=comunidade.e_ponto,
        nivel=nivel,
        raio_km=raio_km,
        janela_h=janela_h,
        n_total=len(medidos),
        n_dentro=len(dentro),
        direcoes_dentro=direcoes_dentro,
        grupos=grupos,
        hora=hora,
        data=data,
        satelites=satelites,
        fontes=fontes,
        gerado_em=agora.isoformat(timespec="minutes"),
    )


def focos_no_raio(
    comunidade: Comunidade, focos: Iterable[Foco], raio_km: float
) -> list[tuple[Foco, float, str]]:
    """Focos a até raio_km da comunidade, com distância e direção (para o mapa da demo)."""
    oeste, sul, leste, norte = geo.caixa_com_folga(comunidade.geometria, raio_km + 1)
    out = []
    for f in focos:
        if oeste <= f.lon <= leste and sul <= f.lat <= norte:
            d, rumo = geo.medir(comunidade.geometria, f.lat, f.lon)
            if d <= raio_km:
                out.append((f, d, rumo))
    return out
