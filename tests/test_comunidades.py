import io
import json
import zipfile

import shapefile

from fogo_perto import comunidades


def test_geojson_funai_nome_em_maiusculas():
    dados = {"features": [{"type": "Feature", "properties": {"terrai_nom": "ALTO RIO DAS PEDRAS", "uf_sigla": "PA"},
                           "geometry": {"type": "Polygon", "coordinates": [[[-52, -3], [-51.9, -3], [-51.9, -2.9], [-52, -3]]]}}]}
    [c] = comunidades.de_geojson(dados, "terra indígena", "Funai")
    assert c.nome == "Terra Indígena Alto Rio das Pedras"
    assert c.uf == "PA" and not c.e_ponto


def test_nao_repete_o_tipo():
    dados = {"features": [{"type": "Feature", "properties": {"nome": "Terra Indígena Boa Vista"},
                           "geometry": {"type": "Point", "coordinates": [-52, -3]}}]}
    assert comunidades.de_geojson(dados, "terra indígena")[0].nome == "Terra Indígena Boa Vista"


def test_csv_pontos():
    [c] = comunidades.de_csv_pontos("nome,lat,lon\nComunidade São José,-2.5,-49.1\n")
    assert c.e_ponto and c.geometria.x == -49.1 and c.fonte == "cadastro próprio"


def test_shapefile_zip_com_filtro_de_uf():
    shp, shx, dbf = io.BytesIO(), io.BytesIO(), io.BytesIO()
    w = shapefile.Writer(shp=shp, shx=shx, dbf=dbf, shapeType=shapefile.POLYGON)
    w.field("nome_uc", "C")
    w.field("uf", "C")
    w.poly([[[-52, -3], [-51.9, -3], [-51.9, -2.9], [-52, -3]]])
    w.record("Reserva Extrativista Exemplo", "PA")
    w.poly([[[-60, -3], [-59.9, -3], [-59.9, -2.9], [-60, -3]]])
    w.record("Parque Exemplo", "AM")
    w.close()
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w") as zf:
        for nome, buf in (("uc.shp", shp), ("uc.shx", shx), ("uc.dbf", dbf)):
            zf.writestr(nome, buf.getvalue())
    coms = comunidades.de_shapefile_zip(z.getvalue(), "unidade de conservação", filtro_uf="PA")
    assert [c.nome for c in coms] == ["Reserva Extrativista Exemplo"]


def test_salvar_e_carregar(tmp_path):
    [c] = comunidades.de_csv_pontos("nome,lat,lon\nAldeia X,-2.5,-49.1\n", tipo="aldeia")
    p = tmp_path / "c.geojson"
    comunidades.salvar_geojson([c], p)
    [d] = comunidades.carregar(p)
    assert d.nome == "Aldeia X" and d.tipo == "aldeia"
    assert json.loads(p.read_text())["features"][0]["geometry"]["type"] == "Point"


def test_url_funai_por_uf():
    u = comunidades.url_funai_tis("pa")
    assert "typeName=Funai:tis_poligonais" in u and "uf_sigla%20LIKE%20%27%25PA%25%27" in u


def test_siglas_dos_dois_cadastros():
    assert comunidades.siglas("PA") == ["PA"]
    assert comunidades.siglas("AMAZONAS, PARÁ") == ["AM", "PA"]
    assert comunidades.siglas("MATO GROSSO DO SUL") == ["MS"]
    for outro in ("SÃO PAULO", "PARANÁ", "PARAÍBA"):
        assert "PA" not in comunidades.siglas(outro)
    assert comunidades.siglas(None) == []


def test_fuso_do_estado():
    def fuso(uf, lon, lat):
        g = {"features": [{"geometry": {"type": "Point", "coordinates": [lon, lat]}, "properties": {"terrai_nom": "X", "uf_sigla": uf}}]}
        return comunidades.de_geojson(g, "terra indígena")[0].fuso

    assert fuso("PA", -52, -4) == "America/Belem"
    assert fuso("AC", -68, -9) == "America/Rio_Branco"
    assert fuso("AM", -60, -3) == "America/Manaus"
    assert fuso("AM", -71, -6) == "America/Eirunepe"  # Vale do Javari
    assert fuso("AM", -67, -0.5) == "America/Manaus"  # Alto Rio Negro
    assert fuso("MT", -54, -12) == "America/Cuiaba"
    assert fuso(None, -52, -4) == "America/Belem"


def test_csv_com_uf_usa_o_fuso_do_estado():
    [c] = comunidades.de_csv_pontos("nome,lat,lon,uf\nAldeia X,-9.0,-68.0,AC\n")
    assert c.fuso == "America/Rio_Branco"
