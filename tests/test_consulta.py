"""Falta de dado não pode virar "o satélite não viu foco"."""

from datetime import UTC, date, datetime, timedelta

import pytest
import requests
from shapely.geometry import box

from fogo_perto import aviso, cli, fatos, fontes, rede, texto
from fogo_perto.llm import redact
from fogo_perto.modelos import Comunidade, Foco

AGORA = datetime(2026, 9, 12, 21, 0, tzinfo=UTC)
CAIXA = (-53.0, -5.0, -51.0, -3.0)
COM = Comunidade("t", "Terra Indígena Teste", "terra indígena", box(-52.1, -4.1, -52.0, -4.0))
CHAVE = "0123456789abcdef0123456789abcdef"
CABECALHO_FIRMS = "latitude,longitude,acq_date,acq_time,satellite,instrument,confidence\n"


def _inpe(*linhas):
    return "lat,lon,satelite,data\n" + "".join(f"{la},{lo},{s},{q}\n" for la, lo, s, q in linhas)


LONGE = (-20.0, -45.0, "GOES-19", "2026-09-12 20:30:00")  # Minas: prova que o arquivo está em dia


@pytest.fixture
def arquivos(monkeypatch):
    """Respostas por pedaço da URL: texto, None (404) ou exceção."""
    mapa = {}

    def falso(url, timeout=60.0):
        for pedaco, r in mapa.items():
            if pedaco in url:
                if isinstance(r, Exception):
                    raise r
                return r
        return None

    monkeypatch.setattr(fontes, "_baixar", falso)
    return mapa


def _fatos(c):
    return fatos.calcular(COM, c.focos, agora=AGORA, dados_completos=c.completa)


def test_sem_nenhum_arquivo_nao_diz_que_nao_ha_foco(arquivos):
    c = fontes.consultar(AGORA, CAIXA)
    f = _fatos(c)
    assert not c.completa and f.nivel == "sem_dados"
    a = aviso.montar(f)
    assert "não viu foco" not in a.texto and "não consegui consultar" in a.texto and "193" in a.texto


def test_arquivos_em_dia_sem_foco_por_perto(arquivos):
    arquivos.update({"20260911": _inpe(LONGE), "20260912": _inpe(LONGE)})
    c = fontes.consultar(AGORA, CAIXA)
    assert c.completa and c.focos == [] and _fatos(c).nivel == "nenhum"


@pytest.mark.parametrize("faltando", ["20260911", "20260912"])
def test_falta_um_dos_dias(arquivos, faltando):
    arquivos.update({"20260911": _inpe(LONGE), "20260912": _inpe(LONGE)})
    arquivos[faltando] = None
    assert _fatos(fontes.consultar(AGORA, CAIXA)).nivel == "sem_dados"


def test_logo_apos_a_meia_noite_utc_o_arquivo_do_dia_pode_faltar(arquivos):
    arquivos["20260912"] = _inpe((-20.0, -45.0, "GOES-19", "2026-09-12 23:50:00"))
    assert fontes.consultar(datetime(2026, 9, 13, 0, 40, tzinfo=UTC), CAIXA).completa
    assert not fontes.consultar(datetime(2026, 9, 13, 4, 0, tzinfo=UTC), CAIXA).completa


def test_arquivo_parado(arquivos):
    velho = _inpe((-20.0, -45.0, "GOES-19", "2026-09-12 09:00:00"))
    arquivos.update({"20260911": velho, "20260912": velho})
    c = fontes.consultar(AGORA, CAIXA)
    assert not c.completa and "parado" in c.falhas[0]


def test_foco_com_dado_parcial_ainda_alerta(arquivos):
    arquivos["20260912"] = _inpe((-4.05, -51.97, "NOAA-20", "2026-09-12 17:00:00"))
    f = _fatos(fontes.consultar(AGORA, CAIXA))
    assert f.nivel == "perto"
    assert texto.AVISO_PARCIAL in aviso.montar(f).texto


def test_uma_fonte_fora_do_ar_nao_derruba_a_outra(arquivos, monkeypatch):
    monkeypatch.setattr(fontes, "NRT_GUARDA_DIAS", 100000)
    arquivos["dataserver"] = requests.ConnectionError("fora do ar")
    arquivos["firms"] = CABECALHO_FIRMS + "-4.05,-51.97,2026-09-12,1700,N20,VIIRS,n\n"
    c = fontes.consultar(AGORA, CAIXA, CHAVE)
    assert c.completa and _fatos(c).nivel == "perto"


def test_firms_usa_a_data_pedida(monkeypatch):
    urls = []
    monkeypatch.setattr(fontes, "_baixar", lambda u, timeout=60: urls.append(u) or CABECALHO_FIRMS)
    fontes._consultar_firms(CHAVE, CAIXA, AGORA, 24)
    assert len(urls) == 3 and all(u.endswith("/2/2026-09-11") for u in urls)


def test_firms_no_passado_distante_nao_conta_como_completa(monkeypatch):
    monkeypatch.setattr(fontes, "_baixar", lambda u, timeout=60: CABECALHO_FIRMS)
    assert not fontes._consultar_firms(CHAVE, CAIXA, datetime(2024, 9, 12, tzinfo=UTC), 24).completa


def test_a_chave_da_nasa_nunca_aparece(monkeypatch, caplog):
    class R:
        status_code = 500

        def raise_for_status(self):
            raise requests.HTTPError(f"500 Server Error for url: https://firms/api/area/csv/{CHAVE}/VIIRS")

    monkeypatch.setattr(rede, "get", lambda url, timeout=60.0: R())
    c = fontes.consultar(AGORA, CAIXA, CHAVE)
    assert not c.completa
    assert "FIRMS" in caplog.text and CHAVE not in caplog.text and CHAVE not in " ".join(c.falhas)
    with pytest.raises(fontes.FonteIndisponivel) as e:
        fontes.baixar_firms(CHAVE, CAIXA)
    assert CHAVE not in str(e.value) and e.value.__suppress_context__


def test_redact_cobre_a_chave_da_nasa(monkeypatch):
    monkeypatch.setenv("FIRMS_MAP_KEY", CHAVE)
    assert redact(f"erro em /csv/{CHAVE}/VIIRS") == "erro em /csv/[chave]/VIIRS"


def test_historico_pede_no_maximo_5_dias_e_cobre_o_periodo(monkeypatch, tmp_path):
    from fogo_perto.config import get_settings

    monkeypatch.setattr(get_settings(), "firms_map_key", CHAVE)
    pedidos = []
    monkeypatch.setattr(fontes, "baixar_firms", lambda k, cx, dias, fontes, data: pedidos.append((data, dias)) or [])
    cli.main(["baixar-focos-historico", "--inicio", "2024-06-01", "--fim", "2024-06-12", "--saida", str(tmp_path / "f.csv")])
    assert pedidos == [(date(2024, 6, 1), 5), (date(2024, 6, 6), 5), (date(2024, 6, 11), 2)]


def test_alertar_mostra_a_falta_de_dados_mesmo_com_so_com_fogo(arquivos, tmp_path, capsys):
    p = tmp_path / "c.csv"
    p.write_text("nome,lat,lon\nAldeia X,-4.0,-52.0\n", encoding="utf-8")
    cli.main(["alertar", "--comunidades", str(p), "--sem-modelo", "--so-com-fogo", "--agora", "2026-09-12T21:00"])
    assert "sem_dados" in capsys.readouterr().out


def _foco(lat, lon, horas, sat, fam):
    return Foco(lat, lon, AGORA - timedelta(hours=horas), sat, fam, "inpe")


def test_a_hora_e_a_da_ultima_vez_que_o_fogo_foi_visto():
    focos = [_foco(-4.05, -51.97, 16, "NOAA-20", "viirs"), _foco(-4.051, -51.971, 0.5, "GOES-19", "goes")]
    f = fatos.calcular(COM, focos, agora=AGORA)
    assert (f.n_total, f.n_focos, f.hora, f.data) == (1, 1, "17h30", "12/09")
    assert f.satelites == ["GOES-19", "NOAA-20"]
