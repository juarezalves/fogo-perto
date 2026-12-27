"""A quadrícula só acelera: o resultado tem de ser igual ao de comparar todos com todos."""

import random
from datetime import UTC, datetime, timedelta

import pytest

from fogo_perto import fatos, geo
from fogo_perto.modelos import ORDEM_FAMILIA, RESOLUCAO_KM, Foco

T = datetime(2026, 9, 12, 21, tzinfo=UTC)


def _sortear(n, semente, lat, lon):
    r = random.Random(semente)
    return [
        Foco(lat + r.uniform(-0.25, 0.25), lon + r.uniform(-0.25, 0.25), T - timedelta(hours=r.uniform(0, 60)),
             "X", r.choice(["viirs", "viirs", "modis", "goes", "outro"]), "inpe")
        for _ in range(n)
    ]


def _repetidos_todos_com_todos(focos, janela_h=48.0):
    mantidos = []
    for f in sorted(focos, key=lambda f: (ORDEM_FAMILIA[f.familia], -f.quando.timestamp())):
        for item in mantidos:
            k = item[0]
            tol = max(RESOLUCAO_KM[f.familia], RESOLUCAO_KM[k.familia])
            if geo.distancia_pontos_km(f.lat, f.lon, k.lat, k.lon) <= tol and abs((f.quando - k.quando).total_seconds()) <= janela_h * 3600:
                item[1] += 1
                break
        else:
            mantidos.append([f, 1])
    return [(f, n) for f, n in mantidos]


def _pontos_todos_com_todos(focos):
    grupos = []
    for f in focos:
        def liga(g, f=f):
            return any(
                geo.distancia_pontos_km(f.lat, f.lon, x.lat, x.lon)
                <= max(fatos.LIGACAO_KM, 1.2 * max(RESOLUCAO_KM[f.familia], RESOLUCAO_KM[x.familia])) for x in g)
        juntos = [g for g in grupos if liga(g)]
        grupos = [g for g in grupos if g not in juntos] + [[f] + [x for g in juntos for x in g]]
    return {frozenset(id(x) for x in g) for g in grupos}


@pytest.mark.parametrize("semente,lat,lon", [(1, 0.0, -52.0), (2, -4.0, 0.0), (3, -17.9, -57.0), (4, 5.2, -60.0), (5, -33.0, -53.0)])
def test_mesmo_resultado(semente, lat, lon):
    focos = _sortear(250, semente, lat, lon)
    unicos = fatos.juntar_repetidos(focos)
    assert unicos == _repetidos_todos_com_todos(focos)
    u = [f for f, _n in unicos]
    assert len(u) < len(focos)
    assert {frozenset(id(x[0]) for x in g) for g in fatos.agrupar_pontos(u)} == _pontos_todos_com_todos(u)


@pytest.mark.parametrize("semente", range(4))
def test_medidor_da_o_mesmo_que_medir(semente):
    import math

    from shapely.geometry import MultiPolygon, Point, Polygon

    r = random.Random(semente)

    def forma(lat, lon):
        borda = [(lon + r.uniform(0.1, 0.4) * math.cos(a / 40 * math.tau), lat + r.uniform(0.1, 0.4) * math.sin(a / 40 * math.tau)) for a in range(40)]
        buraco = [(lon - 0.03, lat - 0.03), (lon + 0.03, lat - 0.03), (lon + 0.03, lat + 0.03), (lon - 0.03, lat + 0.03)]
        return Polygon(borda, [buraco])

    dentro = perto = longe = 0
    for g in (forma(-6, -52), MultiPolygon([forma(-17, -57), forma(-17, -55.8)]), Point(-52, -4)):
        m, c = geo.Medidor(g), g.centroid
        for _ in range(250):
            lat, lon, raio = c.y + r.uniform(-0.5, 0.5), c.x + r.uniform(-0.9, 0.9), r.choice([5, 10, 20])
            d, rumo = geo.medir(g, lat, lon)
            achado = m.ate(lat, lon, raio)
            if d > raio:
                longe += 1
                assert achado is None
            else:
                assert achado == (pytest.approx(d), rumo)
                dentro, perto = dentro + (d == 0), perto + (d > 0)
    assert min(dentro, perto, longe) >= 15
