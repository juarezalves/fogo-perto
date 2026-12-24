from datetime import timedelta

import pytest
from shapely.geometry import Point

from fogo_perto import exemplo, fatos, geo
from fogo_perto.avaliacao import calculo
from fogo_perto.modelos import Comunidade, Foco

CENARIOS = {c.id: c for c in exemplo.cenarios()}


@pytest.mark.parametrize("cid", sorted(CENARIOS))
def test_cenarios_fixos(cid):
    c = CENARIOS[cid]
    f = fatos.calcular(c.comunidade, c.focos, agora=exemplo.AGORA)
    e = c.esperado
    assert f.nivel == e["nivel"]
    assert f.n_total == e["n_total"]
    if "direcao" in e:
        assert f.mais_perto.direcao == e["direcao"]
    if "km" in e:
        assert f.mais_perto.km_min == e["km"]
    if "n_dentro" in e:
        assert f.n_dentro == e["n_dentro"]


def test_conferencia_sem_falhas():
    assert calculo.conferir_cenarios()["falhas"] == []


def test_distancia_bate_com_forca_bruta():
    r = calculo.conferir_distancias(20)
    assert r["focos"] > 30
    assert r["erro_max_m"] < 50


@pytest.mark.parametrize(
    "rumo,esperada",
    [(0, "norte"), (45, "nordeste"), (90, "leste"), (135, "sudeste"), (180, "sul"), (225, "sudoeste"), (270, "oeste"), (315, "noroeste"), (359, "norte")],
)
def test_direcao_do_ponto(rumo, esperada):
    lat, lon = geo.deslocar(-3.0, -52.0, 5, rumo)
    d, direcao = geo.medir(Point(-52.0, -3.0), lat, lon)
    assert d == pytest.approx(5, abs=0.01)
    assert direcao == esperada


def test_deslocar_e_haversine_concordam():
    lat, lon = geo.deslocar(-2.0, -50.0, 12.3, 77)
    assert geo.distancia_pontos_km(-2.0, -50.0, lat, lon) == pytest.approx(12.3, abs=0.001)


def _foco(lat, lon, horas=1, fam="viirs", sat="N20", conf="nominal"):
    return Foco(lat, lon, exemplo.AGORA - timedelta(hours=horas), sat, fam, "nasa", conf)


def test_juntar_repetidos_por_sensor():
    a = _foco(-3.0, -52.0)
    b = _foco(*geo.deslocar(-3.0, -52.0, 1.5, 90), fam="goes", sat="GOES-16")  # dentro do pixel do GOES
    c = _foco(*geo.deslocar(-3.0, -52.0, 3.0, 90), fam="goes", sat="GOES-16")  # fora
    juntos = fatos.juntar_repetidos([a, b, c])
    assert len(juntos) == 2
    assert juntos[0][0] == a and juntos[0][1] == 2


def test_viirs_proximos_nao_se_juntam():
    a = _foco(-3.0, -52.0)
    b = _foco(*geo.deslocar(-3.0, -52.0, 0.5, 0))
    assert len(fatos.juntar_repetidos([a, b])) == 2


def test_viirs_baixa_entra_quando_pedido():
    com = Comunidade("x", "Aldeia Teste", "aldeia", Point(-52.0, -3.0))
    f1 = _foco(*geo.deslocar(-3.0, -52.0, 4, 0), conf="baixa")
    assert fatos.calcular(com, [f1], agora=exemplo.AGORA).nivel == "nenhum"
    assert fatos.calcular(com, [f1], agora=exemplo.AGORA, viirs_baixa=True).nivel == "perto"


def test_familias_filtradas():
    com = Comunidade("x", "Aldeia Teste", "aldeia", Point(-52.0, -3.0))
    g = _foco(*geo.deslocar(-3.0, -52.0, 4, 0), fam="goes", sat="GOES-19", conf=None)
    assert fatos.calcular(com, [g], agora=exemplo.AGORA, familias=("viirs",)).nivel == "nenhum"
    assert fatos.calcular(com, [g], agora=exemplo.AGORA).nivel == "perto"


def test_hora_no_fuso_da_comunidade():
    com = Comunidade("x", "Aldeia Teste", "aldeia", Point(-68.0, -9.0), fuso="America/Rio_Branco")
    f = fatos.calcular(com, [_foco(*geo.deslocar(-9.0, -68.0, 3, 0), horas=0)], agora=exemplo.AGORA)
    assert f.hora == "16h00"  # 21h UTC = 16h no Acre
    f2 = fatos.calcular(Comunidade("y", "Aldeia B", "aldeia", Point(-52.0, -3.0)), [_foco(*geo.deslocar(-3.0, -52.0, 3, 0), horas=0)], agora=exemplo.AGORA)
    assert f2.hora == "18h00"


def test_foco_no_futuro_fica_fora():
    com = Comunidade("x", "Aldeia Teste", "aldeia", Point(-52.0, -3.0))
    f = _foco(*geo.deslocar(-3.0, -52.0, 3, 0), horas=-2)
    assert fatos.calcular(com, [f], agora=exemplo.AGORA).nivel == "nenhum"


def test_poligono_com_buraco():
    from shapely.geometry import Polygon

    externo = exemplo.quadrado(-3.0, -52.0, 40).exterior.coords
    buraco = exemplo.quadrado(-3.0, -52.0, 10).exterior.coords
    com = Comunidade("x", "Terra Indígena Anel", "terra indígena", Polygon(externo, [buraco]))
    # Foco no centro do buraco: fora do território, a 5 km da borda interna.
    f = fatos.calcular(com, [_foco(-3.0, -52.0)], agora=exemplo.AGORA)
    assert f.n_dentro == 0 and f.mais_perto.km_min == 5


def test_fileira_de_pixels_vira_um_ponto_e_fogos_separados_dois():
    fileira = [_foco(*geo.deslocar(-3.0, -52.0, 0.4 * i, 90)) for i in range(8)]  # 2,8 km de frente
    longe = [_foco(*geo.deslocar(-3.0, -52.0, 8, 90))]
    grupos = fatos.agrupar_pontos(fileira + longe)
    assert sorted(len(g) for g in grupos) == [1, 8]


def test_goes_vizinho_entra_no_ponto_com_tolerancia_maior():
    a = _foco(-3.0, -52.0, fam="goes", sat="GOES-19", conf=None)
    b = _foco(*geo.deslocar(-3.0, -52.0, 2.2, 0), fam="goes", sat="GOES-19", conf=None)
    assert len(fatos.agrupar_pontos([a, b])) == 1


def test_pontos_de_fogo_para_o_mapa():
    com = Comunidade("x", "Aldeia Teste", "aldeia", Point(-52.0, -3.0))
    fs = [_foco(*geo.deslocar(-3.0, -52.0, 4 + 0.4 * i, 0)) for i in range(3)] + [_foco(*geo.deslocar(-3.0, -52.0, 6, 180))]
    pontos = fatos.pontos_de_fogo(com, fs, 10)
    assert sorted(p.n_focos for p in pontos) == [1, 3]
    norte = next(p for p in pontos if p.n_focos == 3)
    assert norte.direcao == "norte" and round(norte.km) == 4 and round(norte.km_max) == 5
