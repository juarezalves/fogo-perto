import json
from datetime import UTC, date, datetime

from shapely.geometry import Point, mapping

from fogo_perto import geo
from fogo_perto.avaliacao import historico
from fogo_perto.modelos import Comunidade, Foco


def _foco(lat, lon, dia, fam="viirs"):
    return Foco(lat, lon, datetime(dia.year, dia.month, dia.day, 18, 0, tzinfo=UTC), "N20" if fam == "viirs" else "GOES-16", fam, "nasa", "nominal")


def test_precisao_e_cobertura(tmp_path):
    com = Comunidade("a", "Aldeia Teste", "aldeia", Point(-52.0, -3.0))
    # Fogo real a 4 km ao norte em 10/09 (tem cicatriz); alarme a 6 km ao sul em 15/09 (sem cicatriz).
    n_lat, n_lon = geo.deslocar(-3.0, -52.0, 4, 0)
    s_lat, s_lon = geo.deslocar(-3.0, -52.0, 6, 180)
    focos = [_foco(n_lat, n_lon, date(2024, 9, 10)), _foco(s_lat, s_lon, date(2024, 9, 15))]
    cic = Point(n_lon, n_lat).buffer(0.003)
    # Queima sem foco nenhum (perdida pelo satélite) a 3 km a leste em 20/09.
    l_lat, l_lon = geo.deslocar(-3.0, -52.0, 3, 90)
    cic2 = Point(l_lon, l_lat).buffer(0.003)
    gj = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": mapping(cic), "properties": {"dia": "2024-09-10"}},
        {"type": "Feature", "geometry": mapping(cic2), "properties": {"dia": "2024-09-20"}},
    ]}
    p = tmp_path / "cic.geojson"
    p.write_text(json.dumps(gj))
    cics = historico.ler_cicatrizes(p)
    r = historico.avaliar([com], focos, cics, date(2024, 9, 1), date(2024, 9, 30), raios=(10,), fontes=("viirs",))
    x = r["resultados"]["viirs|10"]
    assert x["alertas"] == 2 and x["confirmados"] == 1 and x["precisao"] == 0.5
    assert x["dias_de_queima"] == 2 and x["dias_de_queima_com_alerta"] == 1 and x["cobertura"] == 0.5


def test_raio_menor_tira_o_alarme_distante(tmp_path):
    com = Comunidade("a", "Aldeia Teste", "aldeia", Point(-52.0, -3.0))
    s_lat, s_lon = geo.deslocar(-3.0, -52.0, 6, 180)
    r = historico.avaliar([com], [_foco(s_lat, s_lon, date(2024, 9, 15))], [], date(2024, 9, 1), date(2024, 9, 30), raios=(5, 10), fontes=("viirs", "goes"))
    assert r["resultados"]["viirs|5"]["alertas"] == 0
    assert r["resultados"]["viirs|10"]["alertas"] == 1
    assert r["resultados"]["goes|10"]["alertas"] == 0


def test_cicatriz_so_com_mes():
    com = Comunidade("a", "Aldeia Teste", "aldeia", Point(-52.0, -3.0))
    lat, lon = geo.deslocar(-3.0, -52.0, 4, 0)
    cic = historico.Cicatriz(Point(lon, lat).buffer(0.003), None, "2024-10")
    r = historico.avaliar([com], [_foco(lat, lon, date(2024, 9, 28))], [cic], date(2024, 9, 1), date(2024, 9, 30), raios=(10,), fontes=("viirs",))
    assert r["resultados"]["viirs|10"]["confirmados"] == 1
