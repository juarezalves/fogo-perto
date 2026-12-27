"""Cruza focos de calor com uma comunidade e calcula os fatos do alerta.

Tudo o que o aviso pode dizer sai daqui: quantos focos, a que distância, em que direção, a que
horas e de quais satélites. O modelo de linguagem nunca calcula nada disso.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from shapely.geometry import Point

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
    return [(vistos[0], len(vistos)) for vistos in _lugares(focos, janela_h)]


def _lugares(focos: Iterable[Foco], janela_h: float) -> list[list[Foco]]:
    """Todas as vezes em que cada lugar foi visto. O primeiro de cada lista é o que fica."""
    ordenados = sorted(focos, key=lambda f: (ORDEM_FAMILIA[f.familia], -f.quando.timestamp()))
    mantidos: list[list[Foco]] = []
    grade = geo.Grade(max(RESOLUCAO_KM.values()), max((abs(f.lat) for f in ordenados), default=0.0))
    for f in ordenados:
        for i in grade.perto(f.lat, f.lon):
            k = mantidos[i][0]
            tol = max(RESOLUCAO_KM[f.familia], RESOLUCAO_KM[k.familia])
            perto = geo.distancia_pontos_km(f.lat, f.lon, k.lat, k.lon) <= tol
            if perto and abs((f.quando - k.quando).total_seconds()) <= janela_h * 3600:
                mantidos[i].append(f)
                break
        else:
            grade.incluir(len(mantidos), f.lat, f.lon)
            mantidos.append([f])
    return mantidos


LIGACAO_KM = 1.5  # focos a até esta distância um do outro são o mesmo ponto de fogo


@dataclass
class PontoDeFogo:
    """Focos vizinhos, que quase sempre são o mesmo fogo: pixels lado a lado do VIIRS ou a
    mesma frente de fogo vista por satélites diferentes."""

    focos: list[Foco]
    km: float  # distância do foco mais perto até a comunidade (0 se algum está dentro)
    direcao: str
    dentro: bool
    km_max: float = 0.0  # distância do foco mais longe do ponto

    @property
    def n_focos(self) -> int:
        return len(self.focos)

    @property
    def lat(self) -> float:
        return sum(f.lat for f in self.focos) / len(self.focos)

    @property
    def lon(self) -> float:
        return sum(f.lon for f in self.focos) / len(self.focos)


def agrupar_pontos(focos: list[Foco], medidos=None) -> list[list[tuple[Foco, float, str]]]:
    """Junta focos vizinhos em pontos de fogo (ligação simples).

    Dois focos ficam no mesmo ponto quando estão a até 1,5 km um do outro, ou a até 1,2 vez o
    pixel do sensor mais grosseiro dos dois (2,4 km para o GOES). Uma fileira de pixels do VIIRS
    ao longo de uma frente de fogo vira um ponto só.
    """
    itens = medidos if medidos is not None else [(f, 0.0, "") for f in focos]
    pai = list(range(len(itens)))

    def raiz(i: int) -> int:
        while pai[i] != i:
            pai[i] = pai[pai[i]]
            i = pai[i]
        return i

    alcance = max(LIGACAO_KM, 1.2 * max(RESOLUCAO_KM.values()))
    grade = geo.Grade(alcance, max((abs(item[0].lat) for item in itens), default=0.0))
    for i, item in enumerate(itens):
        grade.incluir(i, item[0].lat, item[0].lon)
    for i in range(len(itens)):
        for j in grade.perto(itens[i][0].lat, itens[i][0].lon):
            if j <= i:
                continue
            a, b = itens[i][0], itens[j][0]
            tol = max(LIGACAO_KM, 1.2 * max(RESOLUCAO_KM[a.familia], RESOLUCAO_KM[b.familia]))
            if geo.distancia_pontos_km(a.lat, a.lon, b.lat, b.lon) <= tol:
                pai[raiz(i)] = raiz(j)
    grupos: dict[int, list] = defaultdict(list)
    for i, item in enumerate(itens):
        grupos[raiz(i)].append(item)
    return list(grupos.values())


def _ponto(medidor: geo.Medidor, grupo: list[tuple[Foco, float, str]]) -> PontoDeFogo:
    focos = [f for f, _d, _r in grupo]
    internos = [(f, r) for f, d, r in grupo if d == 0.0]
    if internos:
        # Direção da parte do território onde o ponto está, pelo centro dos focos de dentro.
        lat = sum(f.lat for f, _r in internos) / len(internos)
        lon = sum(f.lon for f, _r in internos) / len(internos)
        # O centro dos focos pode cair fora (território em L ou com buraco); aí vale a borda.
        if medidor.geom.covers(Point(lon, lat)):
            rumo = medidor.parte(lat, lon)
        else:
            _d, rumo = geo.medir(medidor.geom, lat, lon)
        return PontoDeFogo(focos, 0.0, rumo, True)
    f, d, rumo = min(grupo, key=lambda x: x[1])
    return PontoDeFogo(focos, d, rumo, False, max(x[1] for x in grupo))


def pontos_de_fogo(comunidade: Comunidade, focos: Iterable[Foco], raio_km: float) -> list[PontoDeFogo]:
    """Pontos de fogo a até raio_km (para o mapa da demo), depois de juntar repetidos."""
    unicos = [f for f, _n in juntar_repetidos(list(focos))]
    medidos = focos_no_raio(comunidade, unicos, raio_km)
    medidor = geo.Medidor(comunidade.geometria)
    return [_ponto(medidor, g) for g in agrupar_pontos([m[0] for m in medidos], medidos)]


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
    dados_completos: bool = True,
) -> Fatos:
    """Fatos do alerta para uma comunidade.

    - janela: só entram focos vistos nas últimas `janela_h` horas antes de `agora`;
    - raio: só entram focos a até `raio_km` km da borda (ou do ponto);
    - VIIRS de confiança baixa fica de fora, a não ser que `viirs_baixa` seja verdadeiro;
    - nível: "dentro" se há foco dentro do território, "perto" se o mais perto está a até
      `perto_km`, "atencao" se está a até `raio_km`, e "nenhum" se o satélite não viu nada;
    - sem foco e com `dados_completos` falso, o nível é "sem_dados": faltou dado, e isso não pode
      virar "o satélite não viu foco";
    - a hora e os satélites contam todas as vezes em que cada lugar foi visto, não só o foco que
      ficou depois de juntar os repetidos.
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
    vistos_no_raio: list[Foco] = []
    medidor = geo.Medidor(comunidade.geometria)
    for vistos in _lugares(candidatos, janela_h):
        f = vistos[0]
        medida = medidor.ate(f.lat, f.lon, raio_km)
        if medida:
            medidos.append((f, *medida))
            vistos_no_raio += vistos

    pontos = [_ponto(medidor, grupo) for grupo in agrupar_pontos([m[0] for m in medidos], medidos)]
    dentro = [p for p in pontos if p.dentro]
    fora = [p for p in pontos if not p.dentro]

    por_direcao: dict[str, list[PontoDeFogo]] = defaultdict(list)
    for p in fora:
        por_direcao[p.direcao].append(p)
    grupos = []
    for rumo, ps in por_direcao.items():
        km_min, menos = _km_inteiro(min(p.km for p in ps))
        mais_longe = max(max(p.km, p.km_max) for p in ps)
        km_max, _ = _km_inteiro(mais_longe)
        if menos and mais_longe >= 1.0:
            km_max = max(km_max, 2)  # 1,3 km não pode virar "menos de 1 km" junto com o mais perto
        grupos.append(Grupo(rumo, len(ps), km_min, km_max, menos, sum(p.n_focos for p in ps)))
    grupos.sort(key=lambda g: (g.menos_de_1km is False, g.km_min, -g.n, geo.DIRECOES.index(g.direcao)))

    direcoes_dentro = sorted({p.direcao for p in dentro}, key=lambda r: (r == "centro", geo.DIRECOES.index(r) if r in geo.DIRECOES else 9))

    if dentro:
        nivel = "dentro"
    elif grupos and grupos[0].km_min <= perto_km:
        nivel = "perto"
    elif grupos:
        nivel = "atencao"
    else:
        nivel = "nenhum" if dados_completos else "sem_dados"

    hora = data = None
    if medidos:
        ultimo = max(f.quando for f in vistos_no_raio).astimezone(ZoneInfo(comunidade.fuso))
        hora = f"{ultimo.hour}h{ultimo.minute:02d}"
        data = f"{ultimo.day:02d}/{ultimo.month:02d}"

    satelites = sorted({nome_satelite(f.satelite) for f in vistos_no_raio})
    fontes = sorted({f.fonte for f in vistos_no_raio})
    return Fatos(
        comunidade=comunidade.nome,
        tipo=comunidade.tipo,
        e_ponto=comunidade.e_ponto,
        nivel=nivel,
        raio_km=raio_km,
        janela_h=janela_h,
        n_total=len(pontos),
        n_dentro=len(dentro),
        n_focos=len(medidos),
        n_focos_dentro=sum(p.n_focos for p in dentro),
        direcoes_dentro=direcoes_dentro,
        grupos=grupos,
        hora=hora,
        data=data,
        satelites=satelites,
        fontes=fontes,
        gerado_em=agora.isoformat(timespec="minutes"),
        dados_completos=dados_completos,
    )


def focos_no_raio(
    comunidade: Comunidade, focos: Iterable[Foco], raio_km: float
) -> list[tuple[Foco, float, str]]:
    """Focos a até raio_km da comunidade, com distância e direção (para o mapa da demo)."""
    oeste, sul, leste, norte = geo.caixa_com_folga(comunidade.geometria, raio_km + 1)
    medidor = geo.Medidor(comunidade.geometria)
    out = []
    for f in focos:
        if oeste <= f.lon <= leste and sul <= f.lat <= norte:
            medida = medidor.ate(f.lat, f.lon, raio_km)
            if medida:
                out.append((f, *medida))
    return out
