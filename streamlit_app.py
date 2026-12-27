"""Demo pública do fogo-perto: escolha uma comunidade e veja o aviso de fogo por perto.

Roda no Streamlit Community Cloud (gratuito). Nos Secrets do app vão, se quiser:
LLM_MODEL e GOOGLE_API_KEY (texto redigido pelo Gemini) e FIRMS_MAP_KEY (focos da NASA e modo
"repetir uma data"). Sem nada disso a demo funciona com o texto fixo e os focos do INPE.
"""

from __future__ import annotations

import logging
import os
import warnings
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import streamlit as st

warnings.filterwarnings("ignore", message=".*Pydantic V1 functionality.*")

try:  # Secrets do Streamlit viram variáveis de ambiente antes de ler a configuração.
    for key, value in st.secrets.items():
        if isinstance(value, str):
            os.environ.setdefault(key, value)
except Exception:
    pass
os.environ.setdefault("LLM_RETRY_WAITS", "3")
REPO_URL = os.environ.get("REPO_URL", "").strip()
if not REPO_URL.startswith("https://"):
    REPO_URL = ""

st.set_page_config(
    page_title="fogo-perto: aviso de fogo perto da comunidade",
    page_icon="🔥",
    layout="centered",
    menu_items={
        "About": "Alerta de fogo para comunidades da Amazônia, de código aberto. Não substitui a brigada nem os órgãos oficiais.",
        "Report a bug": f"{REPO_URL}/issues" if REPO_URL else None,
        "Get help": None,
    },
)

import pydeck as pdk  # noqa: E402
from shapely.geometry import mapping  # noqa: E402

from fogo_perto import aviso, comunidades, exemplo, fatos, fontes, geo  # noqa: E402
from fogo_perto.config import get_settings  # noqa: E402
from fogo_perto.demo import DailyQuota, MinuteLimiter, decide_mode  # noqa: E402
from fogo_perto.llm import build_llm, redact  # noqa: E402

log = logging.getLogger("demo")
settings = get_settings()
FUSO = ZoneInfo(settings.demo_timezone)
COR_FAMILIA = {"viirs": [214, 39, 40], "modis": [245, 124, 0], "goes": [123, 31, 162], "outro": [120, 120, 120]}
ROTULO_NIVEL = {
    "dentro": ("Fogo dentro do território", "red"),
    "perto": ("Fogo perto", "red"),
    "atencao": ("Atenção: fogo na região", "orange"),
    "nenhum": ("O satélite não viu foco por perto", "green"),
    "sem_dados": ("Dados incompletos: não dá para dizer se há fogo", "orange"),
}


@st.cache_resource
def _llm():
    try:
        return build_llm(settings)
    except Exception as exc:
        log.warning("sem modelo: %s", redact(str(exc)))
        return None


@st.cache_resource
def _limites():
    quota = DailyQuota(settings.demo_state_dir / "cota.json", settings.demo_daily_limit, settings.demo_timezone)
    return quota, MinuteLimiter(settings.demo_per_minute_limit)


@st.cache_data(ttl=24 * 3600, show_spinner="Baixando as terras indígenas do Pará na Funai...")
def _tis_para():
    return [(c.id, c.nome, mapping(c.geometria)) for c in comunidades.baixar_funai_tis("PA")]


class _Incompleta(Exception):
    """Leva a consulta incompleta para fora do cache: o Streamlit não guarda exceções, então a
    próxima visita tenta de novo em vez de repetir a falha por 15 minutos."""

    def __init__(self, consulta):
        super().__init__("consulta incompleta")
        self.consulta = consulta


@st.cache_data(ttl=15 * 60, show_spinner="Baixando os focos de calor de agora...")
def _focos_agora(com_key: str, caixa: tuple, tem_chave: bool):
    c = fontes.consultar(datetime.now(UTC), caixa, settings.firms_map_key if tem_chave else None, settings.janela_h)
    if not c.completa:
        raise _Incompleta(c)
    return c.focos


@st.cache_data(ttl=24 * 3600, show_spinner="Baixando os focos dessa data no arquivo da NASA...")
def _focos_data(com_key: str, caixa: tuple, dia: date):
    return fontes.baixar_firms(settings.firms_map_key, caixa, dias=2, fontes=("VIIRS_SNPP_SP", "VIIRS_NOAA20_SP"), data=dia - timedelta(days=1))


def _zoom(oeste, sul, leste, norte) -> float:
    """Zoom que faz a caixa caber inteira num mapa de uns 700 x 450 pixels, com folga."""
    import math

    largura = max(leste - oeste, (norte - sul) * 700 / 450, 0.05)
    return max(5.0, min(12.0, math.log2(700 * 360 / (256 * largura)) - 0.8))


def _mapa(com, lista, pontos, raio_km):
    centro = com.geometria.centroid
    camadas = [
        pdk.Layer(
            "GeoJsonLayer",
            {"type": "Feature", "geometry": mapping(_anel(com, raio_km))},
            stroked=True, filled=True, get_fill_color=[66, 133, 244, 22], get_line_color=[66, 133, 244],
            line_width_min_pixels=2,
        ),
        pdk.Layer(
            "GeoJsonLayer",
            {"type": "Feature", "geometry": mapping(com.geometria)},
            stroked=True, filled=True, get_fill_color=[52, 168, 83, 60], get_line_color=[24, 128, 56],
            line_width_min_pixels=3, point_radius_min_pixels=8, get_point_radius=400,
        ),
    ]
    if pontos:
        camadas.append(pdk.Layer(
            "ScatterplotLayer",
            [{"lat": p.lat, "lon": p.lon, "raio": 700 + 250 * min(p.n_focos, 12),
              "rotulo": f"Ponto de fogo: {p.n_focos} foco(s) de calor" + ("" if p.dentro else f", a {p.km:.0f} km")}
             for p in pontos],
            get_position="[lon, lat]", get_radius="raio", radius_min_pixels=10,
            stroked=True, filled=True, get_fill_color=[234, 67, 53, 90], get_line_color=[197, 34, 31],
            line_width_min_pixels=2, pickable=True,
        ))
    focos = [
        {"lat": f.lat, "lon": f.lon, "cor": COR_FAMILIA[f.familia],
         "rotulo": f"{f.satelite}, {f.quando.astimezone(FUSO):%d/%m %Hh%M}"}
        for f in lista
    ]
    if focos:
        camadas.append(pdk.Layer(
            "ScatterplotLayer", focos, get_position="[lon, lat]", get_fill_color="cor", get_radius=180,
            radius_min_pixels=4, stroked=True, get_line_color=[255, 255, 255], line_width_min_pixels=1, pickable=True,
        ))
    caixa = geo.caixa_com_folga(com.geometria, raio_km + 2)
    st.pydeck_chart(pdk.Deck(
        layers=camadas,
        initial_view_state=pdk.ViewState(latitude=centro.y, longitude=centro.x, zoom=_zoom(*caixa)),
        # Estilo "Voyager" da Carto: ruas, rios em azul e áreas verdes, parecido com o Google Maps,
        # sem chave nem conta. O Google Maps de verdade exige chave de API e os termos do Google.
        map_provider="carto",
        map_style="road",
        tooltip={"text": "{rotulo}"},
    ))
    st.markdown(
        ":green[■] comunidade  ·  :blue[◯] raio do alerta  ·  :red[◯] ponto de fogo  ·  "
        "focos de calor: :red[●] VIIRS (375 m)  :orange[●] MODIS (1 km)  :violet[●] GOES (2 km)"
    )
    st.caption("Um ponto de fogo junta focos vizinhos, a até 1,5 km um do outro, que quase sempre são o mesmo fogo.")


def _anel(com, raio_km):
    """Contorno do raio em volta da comunidade, desenhado no plano da comunidade."""
    import math

    import shapely

    c = com.geometria.centroid
    kx = math.radians(1) * geo.RAIO_TERRA_KM * math.cos(math.radians(c.y))
    ky = math.radians(1) * geo.RAIO_TERRA_KM
    plano = shapely.transform(com.geometria, lambda a: (a - [c.x, c.y]) * [kx, ky])
    return shapely.transform(plano.buffer(raio_km), lambda a: a / [kx, ky] + [c.x, c.y])


def _mostrar(com, lista, agora, raio_km, completa=True):
    f = fatos.calcular(com, lista, agora=agora, raio_km=raio_km, janela_h=settings.janela_h, perto_km=settings.perto_km, dados_completos=completa)
    llm = _llm()
    usar, aviso_limite = decide_mode(
        llm is not None and f.nivel not in ("nenhum", "sem_dados"),
        st.session_state.get("usos_modelo", 0),
        settings.demo_session_limit,
        *_limites(),
    )
    if usar:
        st.session_state["usos_modelo"] = st.session_state.get("usos_modelo", 0) + 1
    av = aviso.montar(f, llm if usar else None)

    titulo, cor = ROTULO_NIVEL[f.nivel]
    st.markdown(f"### :{cor}[{titulo}]")
    st.text_area("Aviso pronto para mandar", av.texto, height=260)
    if av.fonte_nucleo == "modelo":
        st.caption("A primeira frase foi redigida pelo modelo e conferida número por número com os fatos. O resto é texto fixo.")
    elif av.copia:
        st.caption("O modelo devolveu o texto fixo sem mudar nada.")
    elif av.erro_modelo:
        st.caption("O modelo não respondeu, então o aviso saiu com o texto fixo.")
    elif av.motivos_recusa:
        st.caption("O modelo escreveu um texto que não bateu com os fatos, então o aviso saiu com o texto fixo.")
    elif aviso_limite:
        st.caption(aviso_limite)
    inicio = agora - timedelta(hours=settings.janela_h)
    na_janela = [x for x in lista if inicio <= x.quando <= agora]
    perto = [x for x, _d, _r in fatos.focos_no_raio(com, na_janela, raio_km + 15)]
    _mapa(com, perto, fatos.pontos_de_fogo(com, na_janela, raio_km), raio_km)
    with st.expander("Os fatos que o aviso pode usar"):
        st.json(f.to_dict())
        if av.motivos_recusa:
            st.write("Por que o texto do modelo foi recusado:", av.motivos_recusa)


st.title("fogo-perto")
st.write(
    "Avisa quando o satélite vê foco de calor dentro ou perto de uma comunidade da Amazônia. "
    "O código calcula quantos focos, a que distância e em que direção; o modelo só redige, e cada número é conferido."
)

modos = ["Exemplo (dados fictícios)", "Agora (Pará)"]
if settings.firms_map_key:
    modos.append("Repetir uma data")
modo = st.radio("O que você quer ver", modos, horizontal=True)
raio_km = st.select_slider("Raio do alerta", options=[5, 10, 20], value=settings.raio_km, format_func=lambda r: f"{r} km")

if modo.startswith("Exemplo"):
    cen = exemplo.cenarios()
    ABERTURA = next(i for i, c in enumerate(cen) if c.id == "c04")  # abre num caso com fogo e mapa
    escolha = st.selectbox("Cenário", cen, index=ABERTURA, format_func=lambda c: f"{c.comunidade.nome}: {c.descricao}")
    st.caption("Comunidades e focos inventados, em 12/09/2024 às 18h de Belém.")
    _mostrar(escolha.comunidade, escolha.focos, exemplo.AGORA, raio_km)
else:
    try:
        tis = _tis_para()
    except Exception as exc:
        log.warning("Funai fora do ar: %s", exc)
        st.error("Não consegui baixar as terras indígenas na Funai agora. Tente de novo em alguns minutos ou use o modo de exemplo.")
        st.stop()
    from shapely.geometry import shape

    nomes = sorted(tis, key=lambda t: t[1])
    escolha = st.selectbox("Terra indígena (Funai)", nomes, format_func=lambda t: t[1])
    com = comunidades.Comunidade(escolha[0], escolha[1], "terra indígena", shape(escolha[2]), fonte="Funai")
    caixa = geo.caixa_com_folga(com.geometria, 40)
    completa = True
    try:
        if modo.startswith("Agora"):
            try:
                lista = _focos_agora(com.id, caixa, bool(settings.firms_map_key))
            except _Incompleta as inc:
                lista, completa = inc.consulta.focos, False
            agora = datetime.now(UTC)
            if not settings.firms_map_key:
                st.caption("Focos do INPE (sem chave da NASA nesta demo).")
        else:
            dia = st.date_input("Data", value=date(2024, 9, 12), min_value=date(2012, 1, 20), max_value=date.today() - timedelta(days=90),
                                format="DD/MM/YYYY")
            st.caption("Arquivo histórico da NASA (VIIRS). O aviso é o que o fogo-perto teria mandado às 18h desse dia.")
            lista = _focos_data(com.id, caixa, dia)
            agora = datetime.combine(dia, time(18, 0), tzinfo=FUSO).astimezone(UTC)
    except Exception as exc:
        log.warning("fonte de focos falhou: %s", redact(str(exc)))
        st.error("Não consegui baixar os focos de calor agora. Tente de novo em alguns minutos.")
        st.stop()
    _mostrar(com, lista, agora, raio_km, completa)

st.divider()
st.caption(
    "Fontes: focos de calor do INPE e da NASA FIRMS; terras indígenas da Funai. Foco de calor não é incêndio confirmado, "
    "e nuvem ou fumaça podem esconder o fogo. Em caso de incêndio, chame a brigada mais próxima ou ligue 193."
    + (f" Código e avaliação: {REPO_URL}" if REPO_URL else "")
)
