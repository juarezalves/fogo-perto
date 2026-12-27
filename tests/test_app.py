from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = Path(__file__).resolve().parents[1] / "streamlit_app.py"


def test_demo_no_modo_exemplo():
    at = AppTest.from_file(str(APP), default_timeout=60).run()
    assert not at.exception
    aviso = at.text_area[0].value
    assert "Terra Indígena" in aviso or "Aldeia" in aviso
    assert "193" in aviso


def test_demo_troca_de_cenario():
    at = AppTest.from_file(str(APP), default_timeout=60).run()
    sb = at.selectbox[0]
    sb.select_index(3).run()
    assert not at.exception
    assert "dentro do território" in at.text_area[0].value


def test_demo_abre_num_caso_com_fogo():
    at = AppTest.from_file(str(APP), default_timeout=60).run()
    assert "dentro do território" in at.text_area[0].value


def test_demo_ao_vivo_sem_dados_nao_diz_que_nao_ha_foco(monkeypatch):
    from shapely.geometry import box

    from fogo_perto import comunidades, fontes
    from fogo_perto.modelos import Comunidade

    ti = Comunidade("1", "Terra Indígena Teste", "terra indígena", box(-52.1, -4.1, -52.0, -4.0))
    monkeypatch.setattr(comunidades, "baixar_funai_tis", lambda uf: [ti])
    monkeypatch.setattr(fontes, "_baixar", lambda url, timeout=60.0: None)
    at = AppTest.from_file(str(APP), default_timeout=60).run()
    at.radio[0].set_value("Agora (Pará)").run()
    assert not at.exception
    assert "não consegui consultar" in at.text_area[0].value
    assert "não viu foco" not in at.text_area[0].value
