"""Cenários fictícios para os testes, a avaliação do cálculo e o modo de exemplo da demo.

As comunidades e os focos são inventados: nomes que não existem, em lugares escolhidos só para a
geometria ficar realista (latitude do Pará). Nenhum dado real de comunidade entra aqui.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from shapely.geometry import Point, Polygon

from .geo import deslocar
from .modelos import Comunidade, Foco

AGORA = datetime(2024, 9, 12, 21, 0, tzinfo=UTC)  # 18h em Belém, no auge da seca de 2024


def quadrado(lat: float, lon: float, lado_km: float) -> Polygon:
    """Território quadrado com centro em (lat, lon)."""
    meio = lado_km / 2
    cantos = []
    for rumo in (45, 135, 225, 315):
        cantos.append(deslocar(lat, lon, meio * 2**0.5, rumo))
    return Polygon([(lon_, lat_) for lat_, lon_ in cantos])


def retangulo(lat: float, lon: float, largura_km: float, altura_km: float) -> Polygon:
    n_lat, _ = deslocar(lat, lon, altura_km / 2, 0)
    s_lat, _ = deslocar(lat, lon, altura_km / 2, 180)
    _, l_lon = deslocar(lat, lon, largura_km / 2, 90)
    _, o_lon = deslocar(lat, lon, largura_km / 2, 270)
    return Polygon([(o_lon, s_lat), (l_lon, s_lat), (l_lon, n_lat), (o_lon, n_lat)])


@dataclass
class FocoRel:
    """Foco descrito em relação à borda: `km` além da borda leste/oeste/norte/sul do território,
    ou em relação ao centro, quando `do_centro` é verdadeiro."""

    km: float
    rumo: float
    horas_atras: float = 2.0
    familia: str = "viirs"
    satelite: str = "N20"
    confianca: str | None = "nominal"
    do_centro: bool = False


@dataclass
class Cenario:
    id: str
    descricao: str
    comunidade: Comunidade
    focos: list[Foco]
    esperado: dict = field(default_factory=dict)


def _ponto_do_foco(c: Comunidade, r: FocoRel, meio_km: float) -> tuple[float, float]:
    centro = c.geometria.centroid
    if r.do_centro or c.e_ponto:
        return deslocar(centro.y, centro.x, r.km, r.rumo)
    # Território quadrado: anda até a borda no rumo cardeal e depois mais r.km.
    return deslocar(centro.y, centro.x, meio_km + r.km, r.rumo)


def _focos(c: Comunidade, rels: list[FocoRel], meio_km: float) -> list[Foco]:
    out = []
    for r in rels:
        lat, lon = _ponto_do_foco(c, r, meio_km)
        out.append(
            Foco(lat, lon, AGORA - timedelta(hours=r.horas_atras), r.satelite, r.familia,  # type: ignore[arg-type]
                 "exemplo", r.confianca if r.familia == "viirs" else None)
        )
    return out


def _territorio(id_: str, nome: str, lat: float, lon: float, lado: float = 20.0) -> Comunidade:
    return Comunidade(id_, nome, "terra indígena", quadrado(lat, lon, lado), fonte="exemplo fictício")


def _aldeia(id_: str, nome: str, lat: float, lon: float) -> Comunidade:
    return Comunidade(id_, nome, "aldeia", Point(lon, lat), fonte="exemplo fictício")


def cenarios() -> list[Cenario]:
    L = 10.0  # metade do lado dos territórios quadrados de 20 km
    out: list[Cenario] = []

    def add(id_, desc, com, rels, **esperado):
        out.append(Cenario(id_, desc, com, _focos(com, rels, L), esperado))

    t = _territorio
    add("c01", "Nenhum foco por perto", t("t1", "Terra Indígena Igarapé Azul", -3.2, -52.1),
        [FocoRel(40, 90)], nivel="nenhum", n_total=0)
    add("c02", "Três focos vizinhos a leste, a 8 km: um ponto de fogo", t("t2", "Terra Indígena Rio das Garças", -3.6, -51.8),
        [FocoRel(8, 90), FocoRel(8.3, 92), FocoRel(8.6, 88)], nivel="atencao", n_total=1, n_focos=3, direcao="leste", km=8)
    add("c03", "Um foco perto, ao sul, a 3 km", t("t3", "Terra Indígena Serra do Jabuti", -4.0, -52.5),
        [FocoRel(3, 180)], nivel="perto", n_total=1, direcao="sul", km=3)
    add("c04", "Dois focos dentro do território, na parte norte", t("t4", "Terra Indígena Lago Verde", -2.9, -53.0),
        [FocoRel(6, 0, do_centro=True), FocoRel(6.4, 5, do_centro=True), FocoRel(4, 90)],
        nivel="dentro", n_total=2, n_dentro=1, n_focos=3, direcao_dentro="norte")
    add("c05", "Foco colado na borda, a menos de 1 km", t("t5", "Terra Indígena Cachoeira Alta", -3.9, -51.3),
        [FocoRel(0.4, 270)], nivel="perto", n_total=1, direcao="oeste", menos_de_1km=True)
    add("c06", "Aldeia (ponto) com foco a 6 km a nordeste", _aldeia("a1", "Aldeia Pedra Branca", -3.4, -52.9),
        [FocoRel(6, 45)], nivel="atencao", n_total=1, direcao="nordeste", km=6)
    add("c07", "GOES vê o mesmo fogo que o VIIRS: conta uma vez", t("t6", "Terra Indígena Boa Esperança", -3.1, -51.6),
        [FocoRel(7, 90), FocoRel(7.5, 90, familia="goes", satelite="GOES-16", horas_atras=1.5)],
        nivel="atencao", n_total=1, direcao="leste", km=7)
    add("c08", "GOES vê o mesmo pixel seis vezes: conta uma vez", t("t7", "Terra Indígena Morro Alto", -3.7, -52.2),
        [FocoRel(9, 180, familia="goes", satelite="GOES-16", horas_atras=h) for h in (1, 1.2, 1.4, 1.6, 1.8, 2.0)],
        nivel="atencao", n_total=1, direcao="sul", km=9)
    add("c09", "VIIRS de confiança baixa fica de fora", t("t8", "Terra Indígena Mata Funda", -4.2, -52.0),
        [FocoRel(4, 90, confianca="baixa")], nivel="nenhum", n_total=0)
    add("c10", "Foco de ontem (30 horas) fica de fora da janela de 24 horas", t("t9", "Terra Indígena Ponta Fina", -3.3, -51.1),
        [FocoRel(4, 0, horas_atras=30)], nivel="nenhum", n_total=0)
    add("c11", "Foco a 11 km fica fora do raio de 10 km", t("t10", "Terra Indígena Estrela do Sul", -2.8, -52.4),
        [FocoRel(11, 270)], nivel="nenhum", n_total=0)
    add("c12", "Focos em quatro direções", t("t11", "Terra Indígena Quatro Bocas", -3.5, -53.3),
        [FocoRel(2, 0), FocoRel(5, 90), FocoRel(7, 180), FocoRel(9, 270), FocoRel(9.4, 268)],
        nivel="perto", n_total=4, n_focos=5, direcao="norte", km=2, grupos=4)
    grande = Comunidade("t12", "Terra Indígena Rio Largo", "terra indígena", retangulo(-4.5, -53.0, 200, 30), fonte="exemplo fictício")
    out.append(Cenario(
        "c13", "Território de 200 km: a distância é até a borda, não até o centro", grande,
        [Foco(*deslocar(-4.5, -52.2, 0, 0), AGORA - timedelta(hours=3), "N", "viirs", "exemplo", "alta")],
        {"nivel": "dentro", "n_total": 1, "n_dentro": 1, "direcao_dentro": "leste"},
    ))
    lat_b, lon_b = deslocar(-4.5, -53.0, 100 + 6, 90)  # 6 km além da borda leste
    out.append(Cenario(
        "c14", "Território de 200 km com foco 6 km além da borda leste", grande,
        [Foco(lat_b, lon_b, AGORA - timedelta(hours=3), "N", "viirs", "exemplo", "alta")],
        {"nivel": "atencao", "n_total": 1, "direcao": "leste", "km": 6},
    ))
    add("c15", "Quatro pixels do VIIRS do mesmo fogo, a sudeste: um ponto de fogo", t("t13", "Terra Indígena Cipó Seco", -3.0, -51.9),
        [FocoRel(6, 135), FocoRel(6.5, 135), FocoRel(7, 136), FocoRel(7.4, 134)],
        nivel="perto", n_total=1, n_focos=4, direcao="sudeste", km=2)
    add("c16", "Dois fogos separados a leste: dois pontos de fogo", t("t14", "Terra Indígena Dois Rios", -3.8, -52.7),
        [FocoRel(5, 75), FocoRel(5.3, 76), FocoRel(5, 105)],
        nivel="perto", n_total=2, n_focos=3, direcao="leste", km=4)
    return out


def comunidades_exemplo() -> list[Comunidade]:
    vistas = {}
    for c in cenarios():
        vistas.setdefault(c.comunidade.id, c.comunidade)
    return list(vistas.values())


def cenarios_aleatorios(n: int = 40, semente: int = 7) -> list[Cenario]:
    """Cenários sorteados (sempre os mesmos para a mesma semente): território quadrado ou
    aldeia, de 1 a 6 focos a até 12 km, de satélites e horas variados. Servem para conferir o
    cálculo contra uma medida independente e para avaliar o texto do modelo em mais casos."""
    import random

    rnd = random.Random(semente)
    nomes = ["Igarapé Fundo", "Rio Claro", "Pau d'Arco", "Taboca", "Jutaí", "Mutum", "Ariramba", "Cajueiro",
             "Bacabal", "Tracuá", "Piquiá", "Murici", "Jatobá", "Inajá", "Bacuri", "Uxi", "Ipê Roxo", "Sumaúma"]
    out = []
    for i in range(n):
        lat = rnd.uniform(-8.5, -1.0)
        lon = rnd.uniform(-56.0, -48.0)
        nome = nomes[i % len(nomes)]
        if rnd.random() < 0.3:
            com = _aldeia(f"r{i}", f"Aldeia {nome}", lat, lon)
        else:
            lado = rnd.choice([8, 20, 40, 80])
            com = Comunidade(f"r{i}", f"Terra Indígena {nome}", "terra indígena", quadrado(lat, lon, lado), fonte="exemplo fictício")
        focos = []
        for _ in range(rnd.randint(1, 6)):
            centro = com.geometria.centroid
            meio = 0 if com.e_ponto else (com.geometria.bounds[3] - com.geometria.bounds[1]) * 111.2 / 2
            km = rnd.uniform(0, meio + 12)
            la, lo = deslocar(centro.y, centro.x, km, rnd.uniform(0, 360))
            fam = rnd.choice(["viirs", "viirs", "viirs", "modis", "goes"])
            sat = {"viirs": rnd.choice(["N", "N20", "N21"]), "modis": "A", "goes": "GOES-16"}[fam]
            conf = rnd.choice(["nominal", "alta", "baixa"]) if fam == "viirs" else None
            focos.append(Foco(la, lo, AGORA - timedelta(hours=rnd.uniform(0, 30)), sat, fam,  # type: ignore[arg-type]
                              "exemplo", conf))
        out.append(Cenario(f"r{i:02d}", "sorteado", com, focos, {}))
    return out
