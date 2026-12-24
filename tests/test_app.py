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
