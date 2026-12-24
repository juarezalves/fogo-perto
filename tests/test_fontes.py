from datetime import UTC, datetime

import pytest

from fogo_perto import fontes

FIRMS_CSV = """latitude,longitude,bright_ti4,scan,track,acq_date,acq_time,satellite,instrument,confidence,version,bright_ti5,frp,daynight
-3.51234,-52.12345,330.5,0.39,0.36,2024-09-12,1745,N20,VIIRS,n,2.0NRT,295.1,5.2,D
-3.61234,-52.22345,301.2,0.39,0.36,2024-09-12,45,N,VIIRS,l,2.0NRT,290.1,1.1,N
-3.71234,-52.32345,320.0,1.0,1.0,2024-09-12,1610,Aqua,MODIS,76,6.1NRT,300.0,20.0,D
"""

INPE_10MIN = """lat,lon,satelite,data
  -3.531300, -54.575700,GOES-19,2026-12-22 09:30:00
  -3.549600, -54.595200,GOES-19,2026-12-22 09:30:00
"""

INPE_DIARIO = """id,lat,lon,data_hora_gmt,satelite,municipio,estado,pais
abc,-3.5,-52.1,2024-09-12 17:45:00,NPP-375,ALTAMIRA,PARÁ,Brasil
abd,-3.6,-52.2,2024-09-12 16:10:00,AQUA_M-T,ALTAMIRA,PARÁ,Brasil
"""


def test_ler_firms():
    focos = fontes.ler_firms(FIRMS_CSV)
    assert len(focos) == 3
    assert focos[0].quando == datetime(2024, 9, 12, 17, 45, tzinfo=UTC)
    assert focos[0].familia == "viirs" and focos[0].confianca == "nominal"
    assert focos[1].quando.hour == 0 and focos[1].quando.minute == 45 and focos[1].confianca == "baixa"
    assert focos[2].familia == "modis" and focos[2].confianca == "76"
    assert all(f.fonte == "nasa" for f in focos)


def test_ler_firms_resposta_de_erro():
    with pytest.raises(ValueError, match="colunas"):
        fontes.ler_firms("Invalid MAP_KEY.")


def test_ler_inpe_10min_e_diario():
    a = fontes.ler_inpe(INPE_10MIN)
    assert len(a) == 2 and a[0].familia == "goes" and a[0].quando == datetime(2026, 12, 22, 9, 30, tzinfo=UTC)
    b = fontes.ler_inpe(INPE_DIARIO)
    assert [f.familia for f in b] == ["viirs", "modis"]
    assert all(f.fonte == "inpe" for f in b)


def test_familias():
    assert fontes.familia_do_satelite("N21") == "viirs"
    assert fontes.familia_do_satelite("NOAA-20") == "viirs"
    assert fontes.familia_do_satelite("TERRA_M-M") == "modis"
    assert fontes.familia_do_satelite("GOES-16") == "goes"
    assert fontes.familia_do_satelite("METOP-B") == "outro"


def test_csv_proprio_ida_e_volta(tmp_path):
    focos = fontes.ler_firms(FIRMS_CSV)
    p = tmp_path / "f.csv"
    assert fontes.salvar_csv(focos, p) == 3
    de_volta = fontes.ler_csv_proprio(p)
    assert [(f.quando, f.familia, f.confianca) for f in de_volta] == [(f.quando, f.familia, f.confianca) for f in focos]


def test_firms_valida_dias_e_chave():
    with pytest.raises(ValueError):
        fontes.baixar_firms("", (-1, -1, 1, 1))
    with pytest.raises(ValueError):
        fontes.baixar_firms("k", (-1, -1, 1, 1), dias=11)


def test_url_firms(monkeypatch):
    urls = []
    monkeypatch.setattr(fontes, "_baixar", lambda u, timeout=60: urls.append(u) or FIRMS_CSV)
    from datetime import date

    fontes.baixar_firms("CHAVE", (-59.0, -10.0, -46.0, 2.7), dias=10, fontes=("VIIRS_SNPP_SP",), data=date(2024, 9, 1))
    assert urls == ["https://firms.modaps.eosdis.nasa.gov/api/area/csv/CHAVE/VIIRS_SNPP_SP/-59.0000,-10.0000,-46.0000,2.7000/10/2024-09-01"]
